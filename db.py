"""Data layer for the Logic Art site, built for Vercel.

Site content (site info, stats, team, projects, ...)
    Stored in Vercel Global Config (formerly Edge Config), one item per key.
    Read through the Global Config endpoint and cached in memory. Anything
    missing falls back to the defaults in data.py, so the site also runs with
    an empty or unconfigured store.

Contact messages
    Stored in a PRIVATE Vercel Blob store, one JSON file per message under
    messages/. Without Blob configured they go to messages.jsonl when running
    locally; on Vercel (read-only filesystem) that is an error instead.
"""
import json
import logging
import os
import re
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
RETRY_AFTER_ERROR = 10  # seconds before trying Global Config again after a failure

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

MEMBER_DEFAULTS = {"name": "", "role": "", "bio": "", "skills": [], "links": []}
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
}

_lock = threading.Lock()
_state = {"items": None, "at": 0.0, "retry_at": 0.0}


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


def _slugify(text):
    return re.sub(r"[^a-z0-9]+", "-", str(text).lower()).strip("-")


def _normalise(item, defaults, name_key):
    out = {**defaults, **item}
    out["slug"] = out.get("slug") or _slugify(out.get(name_key, "")) or "item"
    if "progress" in defaults:
        try:
            out["progress"] = max(0, min(100, int(out["progress"])))
        except (TypeError, ValueError):
            out["progress"] = defaults["progress"]
    return out


def content(key) -> Any:
    """Return one content block: Global Config value if set, otherwise the data.py default.

    Dicts (site, about) are merged over the defaults, so a partial item is fine.
    Lists (team, projects, ...) replace the default completely when present.
    """
    default = DEFAULTS[key]
    value = _items().get(key)

    if value is None:
        result = default
    elif isinstance(default, dict) and isinstance(value, dict):
        result = {**default, **value}
    elif isinstance(default, list) and isinstance(value, list):
        result = value
    else:
        log.warning("Global Config item %r has the wrong type: using the default", key)
        result = default

    if key == "team":
        return [_normalise(m, MEMBER_DEFAULTS, "name") for m in result if isinstance(m, dict)]
    if key == "projects":
        return [_normalise(p, PROJECT_DEFAULTS, "title") for p in result if isinstance(p, dict)]
    return result


# ---------- Blob (contact messages) ----------

def blob_configured():
    return bool(
        os.environ.get("BLOB_READ_WRITE_TOKEN")
        or os.environ.get("VERCEL_BLOB_READ_WRITE_TOKEN")
        or os.environ.get("BLOB_STORE_ID")
    )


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

    with open(BASE_DIR / "messages.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return "local"


def iter_messages():
    """Yield every stored message as a dict (used by export_messages.py)."""
    from vercel.blob import sync as blob

    for item in blob.query_blobs(prefix="messages/"):
        result = blob.get_blob(item.pathname, access="private")
        yield json.loads(result.body)