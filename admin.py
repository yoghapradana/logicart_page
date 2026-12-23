"""Hidden admin area for the Logic Art site.

It lives at ADMIN_PREFIX and nothing on the public site links to it: you reach it
by typing the address. It stays switched off (404) until ADMIN_PASSWORD_HASH is set.

What you can manage: projects (with photo/video galleries), team members (with
photos), site information (contact details, social links) and contact messages.

Security notes
    * Password check uses a salted hash (make_admin_hash.py creates it); the
      password itself is never stored.
    * Login is signed into Flask's session cookie (HttpOnly, SameSite=Lax, Secure
      on Vercel, 8 hours). Changing the password or username signs everyone out.
    * Every POST needs a CSRF token that is tied to the session.
    * Failed logins are throttled per client address. On Vercel each server
      instance keeps its own counter, so this slows guessing down but is not a hard
      limit: choose a long password.
    * Admin pages are sent with no-store and noindex headers.
    * Uploads are identified by their bytes and re-encoded (see media.py); links
      saved here must start with https:// or http://, so a "javascript:" link can
      never reach a public page.
"""
import csv
import hashlib
import hmac
import io
import logging
import os
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from flask import Blueprint, Response, abort, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash

import db
import media

log = logging.getLogger(__name__)

ADMIN_PREFIX = "/02092019"
SESSION_HOURS = 8
MAX_FAILS = 5  # failed logins per address per window
FAIL_WINDOW = 15 * 60  # seconds
PAGE_SIZE = 20
MAX_GALLERY = 24  # photos and videos per project

STATUSES = ["Completed", "In progress", "Planned"]
LIMITS = {"title": 120, "category": 40, "year": 10, "summary": 300, "description": 3000}

bp = Blueprint("admin", __name__, url_prefix=ADMIN_PREFIX, static_folder="admin_static", static_url_path="/static")

_failures: dict[str, list[float]] = {}


def init_app(app):
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=db.on_vercel(),
        PERMANENT_SESSION_LIFETIME=timedelta(hours=SESSION_HOURS),
    )
    app.jinja_env.globals["admin_csrf_token"] = csrf_token
    app.register_blueprint(bp)


# ---------- authentication ----------

def _credentials():
    return os.environ.get("ADMIN_USERNAME", "admin").strip(), os.environ.get("ADMIN_PASSWORD_HASH", "").strip()


def _fingerprint(username, pw_hash):
    return hashlib.sha256(f"{username}\n{pw_hash}".encode()).hexdigest()[:24]


def _logged_in():
    username, pw_hash = _credentials()
    token = session.get("admin")
    return bool(pw_hash and isinstance(token, str) and hmac.compare_digest(token, _fingerprint(username, pw_hash)))


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


def _client_ip():
    if db.on_vercel():
        forwarded = request.headers.get("X-Forwarded-For", "")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.remote_addr or "unknown"


def _recent_failures(key):
    now = time.time()
    recent = [t for t in _failures.get(key, []) if now - t < FAIL_WINDOW]
    if recent:
        _failures[key] = recent
    else:
        _failures.pop(key, None)
    return recent


def _throttled(ip):
    # "*" counts failures from every address, which slows down guessing from many addresses.
    return len(_recent_failures(ip)) >= MAX_FAILS or len(_recent_failures("*")) >= MAX_FAILS * 10


def _record_failure(ip):
    if len(_failures) > 2000:
        _failures.clear()
    for key in (ip, "*"):
        _failures.setdefault(key, []).append(time.time())


def _password_ok(pw_hash, password):
    try:
        return check_password_hash(pw_hash, password)
    except ValueError:
        return False


@bp.before_request
def guard():
    _, pw_hash = _credentials()
    if not pw_hash:
        abort(404)  # admin is switched off until a password hash is configured

    if request.endpoint == "admin.static":
        return None

    if request.method == "POST":
        sent = request.form.get("csrf", "")
        expected = session.get("csrf", "")
        if not expected or not hmac.compare_digest(sent, expected):
            abort(400, "Your session expired or the form was invalid. Go back, reload the page and try again.")

    if request.endpoint != "admin.login" and not _logged_in():
        return redirect(url_for("admin.login"))
    return None


@bp.after_request
def private_headers(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    return response


@bp.route("/login", methods=["GET", "POST"])
def login():
    if _logged_in():
        return redirect(url_for("admin.dashboard"))

    if request.method == "POST":
        ip = _client_ip()
        if _throttled(ip):
            flash("Too many failed attempts. Please wait a few minutes and try again.", "error")
            return render_template("admin/login.html"), 429

        username, pw_hash = _credentials()
        user_ok = hmac.compare_digest(request.form.get("username", "").strip().encode(), username.encode())
        pass_ok = _password_ok(pw_hash, request.form.get("password", ""))  # always checked: same timing either way
        if user_ok and pass_ok:
            _failures.pop(ip, None)
            session.clear()  # new session on login
            session["admin"] = _fingerprint(username, pw_hash)
            session["csrf"] = secrets.token_hex(16)
            session.permanent = True
            return redirect(url_for("admin.dashboard"))

        _record_failure(ip)
        time.sleep(0.5)
        flash("Wrong username or password.", "error")
        return render_template("admin/login.html"), 401

    return render_template("admin/login.html")


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("admin.login"))


# ---------- helpers ----------

def _save_state(state, done):
    """Save the admin state. Flashes `done` on success or an error on failure. Returns success."""
    try:
        db.save_admin_state(state)
    except Exception:
        log.exception("Could not save admin state")
        flash("Could not save. Check that a private Blob store is connected and try again.", "error")
        return False
    flash(done, "success")
    return True


def _discard_media(names):
    """Delete stored files that nothing uses any more. Best effort: a failure only leaves an unused file."""
    for name in names:
        if name:
            try:
                db.media_delete(name)
            except Exception:
                log.exception("Could not delete unused media file %s", name)


def _commit(state, done, uploaded=None, discard=()):
    """Save the state, then clean up: delete replaced files on success, or the new upload on failure."""
    ok = _save_state(state, done)
    _discard_media(discard if ok else [uploaded])
    return ok


def _load_state():
    """Fresh admin state, or None (with a flashed error) if storage cannot be read."""
    try:
        return db.load_admin_state()
    except Exception:
        log.exception("Could not read admin state")
        flash("Could not read the saved content. Check that a private Blob store is connected.", "error")
        return None


def _projects_from(state):
    """(projects, edited): the admin's saved list if there is one, else the site's baseline."""
    if isinstance(state.get("projects"), list):
        return db.resolve("projects", state["projects"]), True
    return db.baseline("projects"), False


def _team_from(state):
    if isinstance(state.get("team"), list):
        return db.resolve("team", state["team"]), True
    return db.baseline("team"), False


def _site_from(state):
    if isinstance(state.get("site"), dict):
        return db.resolve("site", state["site"]), True
    return db.baseline("site"), False


def _read_upload(field, *, allow_video):
    """Read, check and store the file in request.files[field].

    Returns (name, error). (None, None) means no file was chosen. The file is stored
    already; the caller must delete it again if saving the content then fails.
    """
    upload = request.files.get(field)
    if upload is None or not upload.filename:
        return None, None
    try:
        body, ext = media.process_upload(upload.stream.read(media.MAX_UPLOAD_BYTES + 1), allow_video=allow_video)
    except media.UploadError as e:
        return None, str(e)
    name = db.new_media_name(ext)
    try:
        db.media_put(name, body)
    except Exception:
        log.exception("Could not store an upload")
        return None, "Could not store the file. Check that a private Blob store is connected."
    return name, None


_URL_OK = re.compile(r"(?:https?://[^\s<>\"']+|#)")
_EMAIL_OK = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def _lines(text, max_items=20, max_len=120):
    items = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return [i[:max_len] for i in items[:max_items]]


def _tags(text, max_items=20, max_len=40):
    items = [t.strip() for t in re.split(r"[,\n]", text or "") if t.strip()]
    return [i[:max_len] for i in items[:max_items]]


def _parse_links(text, field, errors, max_items=12):
    """Parse lines like "GitHub | https://github.com/logicart" into [{"label", "url"}]."""
    links = []
    for number, line in enumerate((text or "").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        label, sep, url = (part.strip() for part in line.partition("|"))
        if not sep or not label or len(label) > 40 or len(url) > 300 or not _URL_OK.fullmatch(url):
            errors.append(f"{field}, line {number}: write it as  Label | https://address")
            continue
        links.append({"label": label, "url": url})
    if len(links) > max_items:
        errors.append(f"{field}: at most {max_items} links.")
    return links[:max_items]


def _links_text(links):
    return "\n".join(f"{link['label']} | {link['url']}" for link in links)


def _swap(items, idx, direction):
    """Move items[idx] one place up or down. Returns True if something moved."""
    if direction not in ("up", "down"):
        return False
    target = idx - 1 if direction == "up" else idx + 1
    if 0 <= target < len(items):
        items[idx], items[target] = items[target], items[idx]
        return True
    return False


def _gallery_files(project):
    return [g["file"] for g in project.get("gallery", [])]


# ---------- dashboard ----------

@bp.route("/")
def dashboard():
    mode = db.storage_mode()
    state = {}
    ids, recent = [], []
    try:
        state = db.load_admin_state() if mode != "none" else {}
        ids = db.message_ids()
        recent = db.get_messages(ids[:5])
    except Exception:
        log.exception("Dashboard could not read storage")
        flash("Could not read messages or saved content from storage.", "error")

    handled = set(state.get("_handled", []))
    projects, edited = _projects_from(state)
    return render_template(
        "admin/dashboard.html",
        mode=mode,
        project_count=len(projects),
        projects_edited=edited,
        message_count=len(ids),
        unhandled=sum(1 for i in ids if i not in handled),
        recent=recent,
        handled=handled,
    )


# ---------- site information ----------

def _parse_site(form):
    errors = []
    name = form.get("name", "").strip()
    if not name:
        errors.append("Site name is required.")

    limits = {"name": 60, "tagline": 120, "description": 300, "phone": 30, "location": 120}
    for field, limit in limits.items():
        if len(form.get(field, "").strip()) > limit:
            errors.append(f"{field.capitalize()} is too long (max {limit} characters).")

    email = form.get("email", "").strip()
    if not _EMAIL_OK.fullmatch(email) or len(email) > 254:
        errors.append("Enter a valid email address.")

    whatsapp = re.sub(r"\D", "", form.get("whatsapp", ""))
    if whatsapp and not 8 <= len(whatsapp) <= 15:
        errors.append("WhatsApp number must have 8 to 15 digits, with the country code (for example 628123456789).")

    socials = _parse_links(form.get("socials"), "Social links", errors)
    site = {
        "name": name,
        "tagline": form.get("tagline", "").strip(),
        "description": form.get("description", "").strip(),
        "email": email,
        "phone": form.get("phone", "").strip(),
        "whatsapp": whatsapp,
        "location": form.get("location", "").strip(),
        "socials": socials,
    }
    return site, errors


def _site_values(site):
    return {**site, "socials": _links_text(site.get("socials", []))}


@bp.route("/site", methods=["GET", "POST"])
def site_info():
    state = _load_state()
    if state is None:
        return redirect(url_for("admin.dashboard"))
    current, edited = _site_from(state)

    if request.method == "POST":
        values, errors = _parse_site(request.form)
        if errors:
            for e in errors:
                flash(e, "error")
            return render_template("admin/site_form.html", values=request.form.to_dict(), edited=edited), 400
        state["site"] = values
        _save_state(state, "Site information saved.")
        return redirect(url_for("admin.site_info"))

    return render_template("admin/site_form.html", values=_site_values(current), edited=edited)


@bp.route("/site/reset", methods=["POST"])
def site_reset():
    state = _load_state()
    if state is None:
        return redirect(url_for("admin.site_info"))
    if state.pop("site", None) is not None:
        _save_state(state, "Site information reset to the Global Config / data.py version.")
    return redirect(url_for("admin.site_info"))


# ---------- team ----------

TEAM_LIMITS = {"name": 60, "role": 80, "bio": 600}


def _parse_team(form, taken_slugs, current=None):
    """Validate the team form. current is the member being edited (its URL name never changes)."""
    errors = []
    name = form.get("name", "").strip()
    if not name:
        errors.append("Name is required.")
    for field, limit in TEAM_LIMITS.items():
        if len(form.get(field, "").strip()) > limit:
            errors.append(f"{field.capitalize()} is too long (max {limit} characters).")

    if current:
        slug = current["slug"]
    else:
        slug = db.slugify(name)
        if not slug:
            errors.append("The name needs letters or numbers.")
        n = 2
        while slug and slug in taken_slugs:
            slug = f"{db.slugify(name)}-{n}"
            n += 1

    member = {
        "slug": slug,
        "name": name,
        "role": form.get("role", "").strip(),
        "bio": form.get("bio", "").strip(),
        "skills": _tags(form.get("skills"), max_items=12, max_len=30),
        "links": _parse_links(form.get("links"), "Links", errors),
    }
    return member, errors


def _team_values(member):
    return {
        "name": member["name"],
        "role": member["role"],
        "bio": member["bio"],
        "skills": ", ".join(member["skills"]),
        "links": _links_text(member["links"]),
    }


def _team_form_page(values, title, action, photo, status=200):
    return render_template("admin/team_form.html", values=values, title=title, action=action, photo=photo), status


@bp.route("/team")
def team():
    state = _load_state()
    if state is None:
        return render_template("admin/team.html", members=[], edited=False, failed=True)
    members, edited = _team_from(state)
    return render_template("admin/team.html", members=members, edited=edited, failed=False)


@bp.route("/team/new", methods=["GET", "POST"])
def team_new():
    state = _load_state()
    if state is None:
        return redirect(url_for("admin.team"))
    members, _ = _team_from(state)
    action = url_for("admin.team_new")

    if request.method == "POST":
        member, errors = _parse_team(request.form, {m["slug"] for m in members})
        photo, error = (None, None)
        if not errors:
            photo, error = _read_upload("photo", allow_video=False)
            if error:
                errors.append(error)
        if errors:
            for e in errors:
                flash(e, "error")
            return _team_form_page(request.form.to_dict(), "New team member", action, "", 400)
        member["photo"] = photo or ""
        state["team"] = members + [member]
        _commit(state, f"Added {member['name']}.", uploaded=photo)
        return redirect(url_for("admin.team"))

    return _team_form_page({}, "New team member", action, "")


@bp.route("/team/<slug>/edit", methods=["GET", "POST"])
def team_edit(slug):
    state = _load_state()
    if state is None:
        return redirect(url_for("admin.team"))
    members, _ = _team_from(state)
    idx = next((i for i, m in enumerate(members) if m["slug"] == slug), None)
    if idx is None:
        abort(404)
    current = members[idx]
    action = url_for("admin.team_edit", slug=slug)
    title = f"Edit {current['name']}"

    if request.method == "POST":
        member, errors = _parse_team(request.form, set(), current)
        new_photo, error = (None, None)
        if not errors:
            new_photo, error = _read_upload("photo", allow_video=False)
            if error:
                errors.append(error)
        if errors:
            for e in errors:
                flash(e, "error")
            return _team_form_page(request.form.to_dict(), title, action, current["photo"], 400)

        discard = []
        if new_photo:
            member["photo"] = new_photo
            discard.append(current["photo"])
        elif request.form.get("remove_photo"):
            member["photo"] = ""
            discard.append(current["photo"])
        else:
            member["photo"] = current["photo"]
        members[idx] = member
        state["team"] = members
        _commit(state, f"Saved {member['name']}.", uploaded=new_photo, discard=discard)
        return redirect(url_for("admin.team"))

    return _team_form_page(_team_values(current), title, action, current["photo"])


@bp.route("/team/<slug>/move", methods=["POST"])
def team_move(slug):
    state = _load_state()
    if state is None:
        return redirect(url_for("admin.team"))
    members, _ = _team_from(state)
    idx = next((i for i, m in enumerate(members) if m["slug"] == slug), None)
    if idx is None:
        abort(404)
    if _swap(members, idx, request.form.get("direction")):
        state["team"] = members
        try:
            db.save_admin_state(state)
        except Exception:
            log.exception("Could not save admin state")
            flash("Could not save the new order.", "error")
    return redirect(url_for("admin.team"))


@bp.route("/team/<slug>/delete", methods=["POST"])
def team_delete(slug):
    state = _load_state()
    if state is None:
        return redirect(url_for("admin.team"))
    members, _ = _team_from(state)
    gone = next((m for m in members if m["slug"] == slug), None)
    if gone is None:
        abort(404)
    state["team"] = [m for m in members if m["slug"] != slug]
    _commit(state, f"Removed {gone['name']}.", discard=[gone["photo"]])
    return redirect(url_for("admin.team"))


@bp.route("/team/reset", methods=["POST"])
def team_reset():
    state = _load_state()
    if state is None:
        return redirect(url_for("admin.team"))
    old = state.pop("team", None)
    if old is not None:
        photos = [m.get("photo") for m in db.resolve("team", old)]
        _commit(state, "Team reset to the Global Config / data.py version.", discard=photos)
    return redirect(url_for("admin.team"))


# ---------- projects ----------

def _form_values(project):
    return {
        "title": project["title"],
        "slug": project["slug"],
        "category": project["category"],
        "status": project["status"],
        "progress": project["progress"],
        "year": project["year"],
        "lead": project["lead"],
        "summary": project["summary"],
        "description": project["description"],
        "highlights": "\n".join(project["highlights"]),
        "tech": ", ".join(project["tech"]),
        "video_url": project["video_url"],
    }


def _parse_project(form, taken_slugs, member_slugs):
    """Validate the project form. Returns (project, errors). taken_slugs are URL names already in use."""
    errors = []
    title = form.get("title", "").strip()
    if not title:
        errors.append("Title is required.")

    for field, limit in LIMITS.items():
        if len(form.get(field, "").strip()) > limit:
            errors.append(f"{field.capitalize()} is too long (max {limit} characters).")

    wanted = form.get("slug", "").strip()
    slug = db.slugify(wanted) or db.slugify(title)
    if not slug:
        errors.append("The URL name needs letters or numbers.")
    elif slug in taken_slugs:
        if wanted:
            errors.append(f"Another project already uses the URL name '{slug}'.")
        else:  # derived from the title: make it unique
            n = 2
            while f"{slug}-{n}" in taken_slugs:
                n += 1
            slug = f"{slug}-{n}"

    status = form.get("status", "")
    if status not in STATUSES:
        errors.append("Pick a status from the list.")

    try:
        progress = int(form.get("progress", ""))
        if not 0 <= progress <= 100:
            raise ValueError
    except ValueError:
        errors.append("Progress must be a whole number from 0 to 100.")
        progress = 0

    lead = form.get("lead", "")
    if lead and lead not in member_slugs:
        errors.append("Pick a project lead from the list.")

    video_url = form.get("video_url", "").strip()
    if video_url and (len(video_url) > 300 or not db.video_embed(video_url)):
        errors.append("The video link must be a YouTube or Vimeo address.")

    year = form.get("year", "").strip()
    project = {
        "slug": slug,
        "title": title,
        "category": form.get("category", "").strip() or "Other",
        "status": status,
        "progress": progress,
        "year": int(year) if year.isdigit() else year,
        "lead": lead,
        "summary": form.get("summary", "").strip(),
        "description": form.get("description", "").strip(),
        "highlights": _lines(form.get("highlights")),
        "tech": _tags(form.get("tech")),
        "video_url": video_url,
    }
    return project, errors


def _project_form_page(values, projects, members, title, action, slug=None, status=200):
    categories = sorted({p["category"] for p in projects})
    return (
        render_template(
            "admin/project_form.html",
            values=values,
            title=title,
            action=action,
            slug=slug,
            statuses=STATUSES,
            categories=categories,
            members=members,
        ),
        status,
    )


def _back_to_projects():
    return redirect(url_for("admin.projects"))


@bp.route("/projects")
def projects():
    state = _load_state()
    if state is None:
        return render_template("admin/projects.html", projects=[], edited=False, failed=True)
    items, edited = _projects_from(state)
    return render_template("admin/projects.html", projects=items, edited=edited, failed=False)


@bp.route("/projects/new", methods=["GET", "POST"])
def project_new():
    state = _load_state()
    if state is None:
        return _back_to_projects()
    items, _ = _projects_from(state)
    members, _ = _team_from(state)
    action = url_for("admin.project_new")

    if request.method == "POST":
        project, errors = _parse_project(request.form, {p["slug"] for p in items}, {m["slug"] for m in members})
        if errors:
            for e in errors:
                flash(e, "error")
            return _project_form_page(request.form.to_dict(), items, members, "New project", action, status=400)
        project["gallery"] = []
        state["projects"] = items + [project]
        _save_state(state, f"Added “{project['title']}”. Add photos and videos from the project's Media page.")
        return _back_to_projects()

    blank = {"status": "In progress", "progress": 0, "year": datetime.now(timezone.utc).year, "category": ""}
    return _project_form_page(blank, items, members, "New project", action)


@bp.route("/projects/<slug>/edit", methods=["GET", "POST"])
def project_edit(slug):
    state = _load_state()
    if state is None:
        return _back_to_projects()
    items, _ = _projects_from(state)
    members, _ = _team_from(state)
    idx = next((i for i, p in enumerate(items) if p["slug"] == slug), None)
    if idx is None:
        abort(404)
    action = url_for("admin.project_edit", slug=slug)
    title = f"Edit {items[idx]['title']}"

    if request.method == "POST":
        others = {p["slug"] for i, p in enumerate(items) if i != idx}
        project, errors = _parse_project(request.form, others, {m["slug"] for m in members})
        if errors:
            for e in errors:
                flash(e, "error")
            return _project_form_page(request.form.to_dict(), items, members, title, action, slug, 400)
        project["gallery"] = items[idx]["gallery"]  # photos and videos are managed on the Media page
        items[idx] = project
        state["projects"] = items
        _save_state(state, f"Saved “{project['title']}”.")
        return _back_to_projects()

    return _project_form_page(_form_values(items[idx]), items, members, title, action, slug)


@bp.route("/projects/<slug>/move", methods=["POST"])
def project_move(slug):
    state = _load_state()
    if state is None:
        return _back_to_projects()
    items, _ = _projects_from(state)
    idx = next((i for i, p in enumerate(items) if p["slug"] == slug), None)
    if idx is None:
        abort(404)
    if _swap(items, idx, request.form.get("direction")):
        state["projects"] = items
        try:
            db.save_admin_state(state)
        except Exception:
            log.exception("Could not save admin state")
            flash("Could not save the new order.", "error")
    return _back_to_projects()


@bp.route("/projects/<slug>/delete", methods=["POST"])
def project_delete(slug):
    state = _load_state()
    if state is None:
        return _back_to_projects()
    items, _ = _projects_from(state)
    gone = next((p for p in items if p["slug"] == slug), None)
    if gone is None:
        abort(404)
    state["projects"] = [p for p in items if p["slug"] != slug]
    _commit(state, "Project deleted.", discard=_gallery_files(gone))
    return _back_to_projects()


@bp.route("/projects/reset", methods=["POST"])
def projects_reset():
    state = _load_state()
    if state is None:
        return _back_to_projects()
    old = state.pop("projects", None)
    if old is not None:
        files = [f for p in db.resolve("projects", old) for f in _gallery_files(p)]
        _commit(state, "Projects reset to the Global Config / data.py version.", discard=files)
    return _back_to_projects()


# ---------- project photos and videos ----------

def _find_project(state, slug):
    items, _ = _projects_from(state)
    idx = next((i for i, p in enumerate(items) if p["slug"] == slug), None)
    if idx is None:
        abort(404)
    return items, idx


@bp.route("/projects/<slug>/media")
def project_media(slug):
    state = _load_state()
    if state is None:
        return _back_to_projects()
    items, idx = _find_project(state, slug)
    return render_template(
        "admin/project_media.html",
        project=items[idx],
        max_mb=media.MAX_UPLOAD_BYTES // 1_000_000,
        max_items=MAX_GALLERY,
    )


@bp.route("/projects/<slug>/media/upload", methods=["POST"])
def project_media_upload(slug):
    back = redirect(url_for("admin.project_media", slug=slug))
    state = _load_state()
    if state is None:
        return back
    items, idx = _find_project(state, slug)
    gallery = items[idx]["gallery"]
    if len(gallery) >= MAX_GALLERY:
        flash(f"A project can have at most {MAX_GALLERY} photos and videos.", "error")
        return back

    name, error = _read_upload("file", allow_video=True)
    if error or not name:
        flash(error or "Choose a photo or video first.", "error")
        return back

    gallery.append({"file": name, "caption": request.form.get("caption", "").strip()[:200]})
    state["projects"] = items
    _commit(state, "Added to the gallery.", uploaded=name)
    return back


@bp.route("/projects/<slug>/media/item", methods=["POST"])
def project_media_item(slug):
    back = redirect(url_for("admin.project_media", slug=slug))
    name = request.form.get("file", "")
    if not db.is_media_name(name):
        abort(400)
    state = _load_state()
    if state is None:
        return back
    items, idx = _find_project(state, slug)
    gallery = items[idx]["gallery"]
    pos = next((i for i, g in enumerate(gallery) if g["file"] == name), None)
    if pos is None:
        flash("That file is no longer in this gallery.", "error")
        return back

    action = request.form.get("action")
    discard = []
    if action == "caption":
        gallery[pos]["caption"] = request.form.get("caption", "").strip()[:200]
        done = "Caption saved."
    elif action in ("up", "down"):
        _swap(gallery, pos, action)
        done = "Order saved."
    elif action == "remove":
        discard.append(gallery.pop(pos)["file"])
        done = "Removed from the gallery."
    else:
        abort(400)

    state["projects"] = items
    _commit(state, done, discard=discard)
    return back


# ---------- messages ----------

def _page_number():
    try:
        return max(1, int(request.values.get("page", "1")))
    except ValueError:
        return 1


@bp.route("/messages")
def messages():
    page = _page_number()
    try:
        ids = db.message_ids()
        shown = db.get_messages(ids[(page - 1) * PAGE_SIZE : page * PAGE_SIZE])
        handled = set(db.load_admin_state().get("_handled", [])) if db.storage_mode() != "none" else set()
        failed = False
    except Exception:
        log.exception("Could not read messages")
        flash("Could not read messages. Check that a private Blob store is connected.", "error")
        ids, shown, handled, failed = [], [], set(), True

    pages = max(1, -(-len(ids) // PAGE_SIZE))
    return render_template(
        "admin/messages.html",
        shown=shown,
        handled=handled,
        total=len(ids),
        page=page,
        pages=pages,
        failed=failed,
        subject=quote("Re: your message to Logic Art"),
    )


def _back_to_messages():
    return redirect(url_for("admin.messages", page=_page_number()))


@bp.route("/messages/handled", methods=["POST"])
def message_handled():
    msg_id = request.form.get("id", "")
    if not db.is_message_id(msg_id):
        abort(400)
    state = _load_state()
    if state is None:
        return _back_to_messages()
    handled = set(state.get("_handled", []))
    if request.form.get("value") == "1":
        handled.add(msg_id)
    else:
        handled.discard(msg_id)
    state["_handled"] = sorted(handled)
    try:
        db.save_admin_state(state)
    except Exception:
        log.exception("Could not save admin state")
        flash("Could not save. Check that a private Blob store is connected.", "error")
    return _back_to_messages()


@bp.route("/messages/delete", methods=["POST"])
def message_delete():
    msg_id = request.form.get("id", "")
    if not db.is_message_id(msg_id):
        abort(400)
    try:
        db.delete_message(msg_id)
    except Exception:
        log.exception("Could not delete message")
        flash("Could not delete the message.", "error")
        return _back_to_messages()

    state = _load_state()
    if state is not None and msg_id in state.get("_handled", []):
        state["_handled"] = [i for i in state["_handled"] if i != msg_id]
        try:
            db.save_admin_state(state)
        except Exception:
            log.exception("Could not tidy handled marks")
    flash("Message deleted.", "success")
    return _back_to_messages()


def _csv_safe(value):
    """Stop spreadsheets from running text that starts like a formula."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


@bp.route("/messages.csv")
def messages_csv():
    try:
        rows = db.get_messages(db.message_ids())
    except Exception:
        log.exception("Could not export messages")
        flash("Could not read messages for the export.", "error")
        return redirect(url_for("admin.messages"))

    rows.sort(key=lambda m: m["created_at"])
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["created_at", "name", "email", "message"])
    for m in rows:
        writer.writerow([_csv_safe(m[k]) for k in ("created_at", "name", "email", "message")])
    body = "\ufeff" + out.getvalue()  # BOM so Excel opens it as UTF-8
    return Response(
        body,
        mimetype="text/csv",
        headers={"Content-Disposition": 'attachment; filename="messages.csv"'},
    )