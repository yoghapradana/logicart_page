"""Data layer for the Logic Art site, built for Vercel.

Site content (site info, stats, team, projects, ...)
    Read from three layers, highest priority first:
      1. Admin edits, saved from the hidden admin area into a PRIVATE Vercel Blob
         store (or into content_overrides.json when running locally without Blob).
      2. Vercel Global Config (formerly Edge Config), one item per key, filled by
         seed.py. Read through its endpoint and cached in memory.
      3. The defaults in data.py, so the site also runs with nothing configured.

Contact messages
    Stored in the same PRIVATE Blob store, one JSON file per message under
    messages/. Without Blob configured they go to messages.jsonl when running
    locally; on Vercel (read-only filesystem) that is an error instead.

Photos and videos (team photos, project documentation)
    Stored in the same PRIVATE Blob store under media/ (or in local_media/ when
    running locally without Blob) and served to visitors through the site's own
    /media/<file> route, so the store itself never has to be public.

Admin state (content edits and "handled" marks)
    One JSON document. Every save writes an immutable copy under content/versions/
    (the admin reads the newest one, so two quick edits can never overwrite each
    other through a stale cache) and refreshes content/overrides.json, the copy the
    public site reads. The newest KEEP_VERSIONS copies are kept as a history.
"""
import hashlib
import json
import logging
import os
import re
import secrets
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import data

log = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent
API_BASE = "https://api.vercel.com"
HTTP_TIMEOUT = 5  # seconds
RETRY_AFTER_ERROR = 10  # seconds before trying a store again after a failure

STATE_BLOB = "content/overrides.json"  # newest admin state, read by the public site
VERSIONS_PREFIX = "content/versions/"  # immutable history, read by the admin
KEEP_VERSIONS = 20
LOCAL_STATE_FILE = BASE_DIR / "content_overrides.json"
LOCAL_MESSAGES_FILE = BASE_DIR / "messages.jsonl"
LOCAL_MEDIA_DIR = BASE_DIR / "local_media"
MEDIA_PREFIX = "media/"

# One Global Config item per key. Values come from data.py until you seed them.
DEFAULTS = {
    "site": data.SITE,
    "stats": data.STATS,
    "about": data.ABOUT,
    "services": data.SERVICES,
    "team": data.TEAM,
    "projects": data.PROJECTS,
    "process": data.PROCESS,
    "tech": data.TECH,
    "testimonials": data.TESTIMONIALS,
}

MEMBER_DEFAULTS = {"name": "", "role": "", "bio": "", "skills": [], "links": [], "photo": ""}
PROJECT_DEFAULTS = {
    "title": "",
    "category": "Other",
    "status": "Completed",
    "progress": 100,
    "year": "",
    "lead": "",
    "summary": "",
    "description": "",
    "highlights": [],
    "tech": [],
    "gallery": [],  # [{"file": "<media name>", "caption": ""}]
    "video_url": "",  # YouTube or Vimeo link, shown as an embedded player
}

_lock = threading.Lock()
_state = {"items": None, "at": 0.0, "retry_at": 0.0}
_ov_lock = threading.Lock()
_ov = {"data": None, "at": 0.0, "retry_at": 0.0}


def load_env():
    """Load .env, then the optional .env.local. Variables already set in the environment win."""
    from dotenv import load_dotenv

    load_dotenv(BASE_DIR / ".env")
    load_dotenv(BASE_DIR / ".env.local")


def on_vercel():
    return bool(os.environ.get("VERCEL"))


# ---------- HTTP ----------

def _request(method, url, headers=None, payload=None):
    """Small JSON-over-HTTP helper (stdlib only). Raises urllib errors."""
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    all_headers = {"Accept": "application/json", **(headers or {})}
    if body is not None:
        all_headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, method=method, headers=all_headers)
    with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
        raw = resp.read()
    return json.loads(raw) if raw else None


# ---------- Global Config (site content) ----------

def _connection():
    """Return (base_url, config_id, token) from GLOBAL_CONFIG / EDGE_CONFIG, or None."""
    raw = (os.environ.get("GLOBAL_CONFIG") or os.environ.get("EDGE_CONFIG") or "").strip()
    if not raw:
        return None
    parts = urllib.parse.urlparse(raw)
    token = urllib.parse.parse_qs(parts.query).get("token", [""])[0]
    config_id = parts.path.strip("/")
    if parts.scheme != "https" or not parts.netloc or not config_id or not token:
        raise RuntimeError(
            "GLOBAL_CONFIG is not a valid connection string. "
            "Expected: https://global-config.vercel.com/<id>?token=<token>"
        )
    return f"https://{parts.netloc}", config_id, token


def _cache_ttl():
    try:
        return max(0, int(os.environ.get("CONTENT_CACHE_SECONDS", "60")))
    except ValueError:
        return 60


def _items():
    """All Global Config items as a dict. Cached; {} if not configured or unreachable."""
    conn = _connection()
    if conn is None:
        return {}

    def fresh(now):
        return _state["items"] is not None and now - _state["at"] < _cache_ttl()

    now = time.monotonic()
    if fresh(now):
        return _state["items"]
    with _lock:
        now = time.monotonic()
        if fresh(now):
            return _state["items"]
        if now < _state["retry_at"]:
            return _state["items"] or {}
        base, config_id, token = conn
        try:
            items = _request("GET", f"{base}/{config_id}/items", {"Authorization": f"Bearer {token}"})
            if not isinstance(items, dict):
                raise ValueError("unexpected response from Global Config")
        except Exception:
            log.exception("Could not read Global Config: serving cached or default content")
            _state["retry_at"] = now + RETRY_AFTER_ERROR
            return _state["items"] or {}
        _state.update(items=items, at=now, retry_at=0.0)
        return items


def clear_cache():
    _state.update(items=None, at=0.0, retry_at=0.0)
    _ov.update(data=None, at=0.0, retry_at=0.0)


def slugify(text):
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")


def _normalise(item, defaults, name_key):
    out = {**defaults, **item}
    out["slug"] = out.get("slug") or slugify(out.get(name_key, "")) or "item"
    if "progress" in defaults:
        try:
            out["progress"] = max(0, min(100, int(out["progress"])))
        except (TypeError, ValueError):
            out["progress"] = defaults["progress"]
    if "photo" in defaults:
        out["photo"] = out["photo"] if is_media_name(out["photo"]) else ""
    if "gallery" in defaults:
        raw = out["gallery"] if isinstance(out["gallery"], list) else []
        out["gallery"] = [
            {"file": g["file"], "caption": str(g.get("caption") or "")[:200]}
            for g in raw
            if isinstance(g, dict) and is_media_name(g.get("file"))
        ]
        # The first photo of the gallery is the cover shown on project cards.
        out["cover"] = next((g["file"] for g in out["gallery"] if media_kind(g["file"]) == "image"), "")
    if "video_url" in defaults:
        out["video_url"] = str(out["video_url"] or "")
    return out


def resolve(key, value) -> Any:
    """Turn a stored value into a content block, falling back to the data.py default.

    Dicts (site, about) are merged over the defaults, so a partial item is fine.
    Lists (team, projects, ...) replace the default completely, even when empty.
    """
    default = DEFAULTS[key]

    if value is None:
        result = default
    elif isinstance(default, dict) and isinstance(value, dict):
        result = {**default, **value}
    elif isinstance(default, list) and isinstance(value, list):
        result = value
    else:
        log.warning("Stored value for %r has the wrong type: using the default", key)
        result = default

    if key == "team":
        return [_normalise(m, MEMBER_DEFAULTS, "name") for m in result if isinstance(m, dict)]
    if key == "projects":
        return [_normalise(p, PROJECT_DEFAULTS, "title") for p in result if isinstance(p, dict)]
    return result


def baseline(key) -> Any:
    """Content without admin edits: Global Config if set, otherwise data.py."""
    return resolve(key, _items().get(key))


def content(key) -> Any:
    """Content as the public site shows it: admin edit, else Global Config, else data.py."""
    overrides = _overrides()
    return resolve(key, overrides[key] if key in overrides else _items().get(key))


def has_override(key):
    return key in _overrides()


# ---------- Blob storage ----------

def blob_configured():
    return bool(
        os.environ.get("BLOB_READ_WRITE_TOKEN")
        or os.environ.get("VERCEL_BLOB_READ_WRITE_TOKEN")
        or os.environ.get("BLOB_STORE_ID")
    )


def storage_mode():
    """Where admin edits and messages live: "blob", "local" (files next to the app) or "none"."""
    if blob_configured():
        return "blob"
    return "none" if on_vercel() else "local"


def _as_dict(value):
    return value if isinstance(value, dict) else {}


def _read_local_state():
    try:
        return _as_dict(json.loads(LOCAL_STATE_FILE.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return {}


def _read_public_state():
    """The copy of the admin state that the public site reads. {} if there is none."""
    mode = storage_mode()
    if mode == "blob":
        from vercel.blob import sync as blob

        try:
            result = blob.get_blob(STATE_BLOB, access="private")
        except blob.BlobNotFoundError:
            return {}
        return _as_dict(json.loads(result.body))
    if mode == "local":
        return _read_local_state()
    return {}


def _overrides():
    """Admin edits as a dict, cached like Global Config. {} if none or unreachable."""
    if storage_mode() == "none":
        return {}

    def fresh(now):
        return _ov["data"] is not None and now - _ov["at"] < _cache_ttl()

    now = time.monotonic()
    if fresh(now):
        return _ov["data"]
    with _ov_lock:
        now = time.monotonic()
        if fresh(now):
            return _ov["data"]
        if now < _ov["retry_at"]:
            return _ov["data"] or {}
        try:
            state = _read_public_state()
        except Exception:
            log.exception("Could not read admin edits: serving cached or default content")
            _ov["retry_at"] = now + RETRY_AFTER_ERROR
            return _ov["data"] or {}
        _ov.update(data=state, at=now, retry_at=0.0)
        return state


# ---------- Admin state (content edits, handled marks) ----------

def load_admin_state():
    """The newest saved admin state, read straight from storage (never from the cache)."""
    mode = storage_mode()
    if mode == "blob":
        from vercel.blob import sync as blob

        names = [b.pathname for b in blob.query_blobs(prefix=VERSIONS_PREFIX)]
        if not names:
            return {}
        result = blob.get_blob(max(names), access="private")
        return _as_dict(json.loads(result.body))
    if mode == "local":
        return _read_local_state()
    raise RuntimeError("Vercel Blob is not configured: connect a private Blob store to this project")


def save_admin_state(state):
    """Save the admin state. Raises if it cannot be stored."""
    mode = storage_mode()
    payload = json.dumps(state, ensure_ascii=False, indent=2).encode("utf-8")

    if mode == "blob":
        from vercel.blob import sync as blob

        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        blob.put_blob(
            f"{VERSIONS_PREFIX}{stamp}.json",
            payload,
            access="private",
            content_type="application/json",
            add_random_suffix=False,
        )
        blob.put_blob(
            STATE_BLOB,
            payload,
            access="private",
            content_type="application/json",
            add_random_suffix=False,
            allow_overwrite=True,
            cache_control_max_age=60,
        )
        try:
            old = sorted(b.pathname for b in blob.query_blobs(prefix=VERSIONS_PREFIX))[:-KEEP_VERSIONS]
            if old:
                blob.delete_blob(old)
        except Exception:
            log.exception("Could not prune old admin versions")
    elif mode == "local":
        tmp = LOCAL_STATE_FILE.with_suffix(".tmp")
        tmp.write_bytes(payload)
        os.replace(tmp, LOCAL_STATE_FILE)
    else:
        raise RuntimeError("Vercel Blob is not configured: connect a private Blob store to this project")

    # The instance that saved sees its own change at once; others catch up within the cache TTL.
    _ov.update(data=json.loads(payload), at=time.monotonic(), retry_at=0.0)


# ---------- Contact messages ----------

def save_message(entry):
    """Store a contact message. Returns "blob" or "local". Raises if it cannot be stored."""
    now = datetime.now(timezone.utc)
    record = {**entry, "created_at": now.isoformat(timespec="seconds")}

    if blob_configured():
        from vercel.blob import sync as blob

        blob.put_blob(
            f"messages/{now:%Y-%m}/{now:%Y%m%dT%H%M%SZ}.json",
            json.dumps(record, ensure_ascii=False).encode("utf-8"),
            access="private",
            content_type="application/json",
            add_random_suffix=True,
        )
        return "blob"

    if on_vercel():
        raise RuntimeError("Vercel Blob is not configured: connect a private Blob store to this project")

    with open(LOCAL_MESSAGES_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return "local"


MESSAGE_DEFAULTS = {"name": "", "email": "", "message": "", "created_at": ""}
_BLOB_MESSAGE_ID = re.compile(r"messages/[A-Za-z0-9_./-]+\.json")
_LOCAL_MESSAGE_ID = re.compile(r"[0-9a-f]{16}")


def is_message_id(value):
    """True if value looks like an id returned by message_ids() (checked before any delete/update)."""
    if not isinstance(value, str):
        return False
    if storage_mode() == "blob":
        return bool(_BLOB_MESSAGE_ID.fullmatch(value)) and ".." not in value
    return bool(_LOCAL_MESSAGE_ID.fullmatch(value))


def _local_message_id(record):
    key = [record.get("created_at"), record.get("name"), record.get("email"), record.get("message")]
    return hashlib.sha1(json.dumps(key, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def _local_records():
    """[(id, record)] for messages.jsonl, oldest first. Unreadable lines are skipped."""
    out = []
    try:
        with open(LOCAL_MESSAGES_FILE, encoding="utf-8") as f:
            for line in f:
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if isinstance(record, dict):
                    out.append((_local_message_id(record), record))
    except FileNotFoundError:
        pass
    return out


def message_ids():
    """Ids of all stored messages, newest first."""
    mode = storage_mode()
    if mode == "blob":
        from vercel.blob import sync as blob

        return sorted((b.pathname for b in blob.query_blobs(prefix="messages/")), reverse=True)
    if mode == "local":
        return [i for i, _ in reversed(_local_records())]
    return []


def get_messages(ids):
    """Load the given messages (same order as ids). Each is a dict with an "id" key."""
    mode = storage_mode()
    out = []
    if mode == "blob":
        from vercel.blob import sync as blob

        for msg_id in ids:
            if not is_message_id(msg_id):
                continue
            try:
                record = _as_dict(json.loads(blob.get_blob(msg_id, access="private").body))
            except blob.BlobNotFoundError:
                continue
            except ValueError:
                record = {"message": "(this message file could not be read)"}
            out.append({**MESSAGE_DEFAULTS, **record, "id": msg_id})
    elif mode == "local":
        by_id = dict(_local_records())
        for msg_id in ids:
            if msg_id in by_id:
                out.append({**MESSAGE_DEFAULTS, **by_id[msg_id], "id": msg_id})
    return out


def delete_message(msg_id):
    """Permanently delete one message. Returns False if it was not found."""
    if not is_message_id(msg_id):
        raise ValueError("invalid message id")
    mode = storage_mode()
    if mode == "blob":
        from vercel.blob import sync as blob

        try:
            blob.delete_blob(msg_id)
        except blob.BlobNotFoundError:
            return False
        return True
    if mode == "local":
        try:
            lines = LOCAL_MESSAGES_FILE.read_text(encoding="utf-8").split("\n")
        except FileNotFoundError:
            return False
        kept, removed = [], False
        for line in lines:
            if line and not removed:
                try:
                    record = json.loads(line)
                except ValueError:
                    record = None
                if isinstance(record, dict) and _local_message_id(record) == msg_id:
                    removed = True
                    continue
            kept.append(line)
        if removed:
            tmp = LOCAL_MESSAGES_FILE.with_suffix(".tmp")
            tmp.write_text("\n".join(kept), encoding="utf-8")
            os.replace(tmp, LOCAL_MESSAGES_FILE)
        return removed
    raise RuntimeError("Vercel Blob is not configured: connect a private Blob store to this project")


def iter_messages():
    """Yield every stored message as a dict, newest first (used by export_messages.py)."""
    yield from get_messages(message_ids())


# ---------- Photos and videos ----------

MEDIA_TYPES = {
    "jpg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "mp4": "video/mp4",
    "webm": "video/webm",
}
_MEDIA_NAME = re.compile(r"[0-9a-f]{20}\.(?:jpg|png|webp|mp4|webm)")


def is_media_name(value):
    """True for names made by new_media_name(): 20 random hex characters and a known extension."""
    return isinstance(value, str) and bool(_MEDIA_NAME.fullmatch(value))


def new_media_name(ext):
    if ext not in MEDIA_TYPES:
        raise ValueError(f"unsupported media type: {ext!r}")
    return f"{secrets.token_hex(10)}.{ext}"


def media_type(name):
    return MEDIA_TYPES[name.rsplit(".", 1)[1]]


def media_kind(name):
    """"image" or "video"."""
    return "video" if media_type(name).startswith("video/") else "image"


def media_put(name, body):
    """Store one file. Raises if it cannot be stored."""
    if not is_media_name(name):
        raise ValueError("invalid media name")
    mode = storage_mode()
    if mode == "blob":
        from vercel.blob import sync as blob

        blob.put_blob(
            MEDIA_PREFIX + name,
            body,
            access="private",
            content_type=media_type(name),
            add_random_suffix=False,
        )
    elif mode == "local":
        LOCAL_MEDIA_DIR.mkdir(exist_ok=True)
        tmp = LOCAL_MEDIA_DIR / (name + ".tmp")
        tmp.write_bytes(body)
        os.replace(tmp, LOCAL_MEDIA_DIR / name)
    else:
        raise RuntimeError("Vercel Blob is not configured: connect a private Blob store to this project")


def media_get(name):
    """The file's bytes, or None if it does not exist."""
    if not is_media_name(name):
        return None
    mode = storage_mode()
    if mode == "blob":
        from vercel.blob import sync as blob

        try:
            return blob.get_blob(MEDIA_PREFIX + name, access="private").body
        except blob.BlobNotFoundError:
            return None
    if mode == "local":
        try:
            return (LOCAL_MEDIA_DIR / name).read_bytes()
        except FileNotFoundError:
            return None
    return None


def media_delete(name):
    """Delete one file. Returns False if it was not there."""
    if not is_media_name(name):
        raise ValueError("invalid media name")
    mode = storage_mode()
    if mode == "blob":
        from vercel.blob import sync as blob

        try:
            blob.delete_blob(MEDIA_PREFIX + name)
        except blob.BlobNotFoundError:
            return False
        return True
    if mode == "local":
        try:
            (LOCAL_MEDIA_DIR / name).unlink()
        except FileNotFoundError:
            return False
        return True
    raise RuntimeError("Vercel Blob is not configured: connect a private Blob store to this project")


_YOUTUBE = re.compile(
    r"https?://(?:www\.|m\.)?(?:youtube\.com/(?:watch\?(?:[^#\s]*&)?v=|embed/|shorts/)|youtu\.be/)"
    r"([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])"
)
_VIMEO = re.compile(r"https?://(?:www\.)?vimeo\.com/(?:video/)?(\d{6,12})(?!\d)")


def video_embed(url):
    """Player address for a YouTube or Vimeo link, or None. Only these two hosts are ever produced."""
    text = str(url or "").strip()
    match = _YOUTUBE.match(text)
    if match:
        return f"https://www.youtube-nocookie.com/embed/{match.group(1)}"
    match = _VIMEO.match(text)
    if match:
        return f"https://player.vimeo.com/video/{match.group(1)}"
    return None