import json
import os
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, abort, flash, redirect, render_template, request, url_for

import data

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

app = Flask(__name__)

SECRET_KEY = os.environ.get("SECRET_KEY")
if not SECRET_KEY:
    raise RuntimeError(
        "SECRET_KEY is not set. Copy .env.example to .env and set a value, e.g.\n"
        '  python -c "import secrets; print(secrets.token_hex(32))"'
    )
app.config["SECRET_KEY"] = SECRET_KEY


@app.context_processor
def inject_globals():
    return {"site": data.SITE, "year": datetime.now().year}


def team_by_slug():
    return {m["slug"]: m for m in data.TEAM}


@app.route("/")
def home():
    return render_template(
        "index.html",
        stats=data.STATS,
        about=data.ABOUT,
        services=data.SERVICES,
        projects=data.PROJECTS[:3],
        process=data.PROCESS,
        tech=data.TECH,
        testimonials=data.TESTIMONIALS,
        team=data.TEAM,
    )


@app.route("/team")
def team():
    return render_template("team.html", team=data.TEAM)


@app.route("/portfolio")
def portfolio():
    categories = sorted({p["category"] for p in data.PROJECTS})
    return render_template(
        "portfolio.html",
        projects=data.PROJECTS,
        categories=categories,
        members=team_by_slug(),
    )


@app.route("/portfolio/<slug>")
def project(slug):
    projects = data.PROJECTS
    idx = next((i for i, p in enumerate(projects) if p["slug"] == slug), None)
    if idx is None:
        abort(404)
    return render_template(
        "project.html",
        project=projects[idx],
        lead=team_by_slug().get(projects[idx]["lead"]),
        prev_project=projects[idx - 1] if idx > 0 else None,
        next_project=projects[idx + 1] if idx < len(projects) - 1 else None,
    )


@app.route("/contact", methods=["GET", "POST"])
def contact():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip()
        message = request.form.get("message", "").strip()

        if not (name and email and message):
            flash("Please fill in all fields.", "error")
            return render_template("contact.html", form=request.form), 400

        entry = {
            "time": datetime.now().isoformat(timespec="seconds"),
            "name": name,
            "email": email,
            "message": message,
        }
        with open(BASE_DIR / "messages.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

        flash("Thanks! We received your message and will reply soon.", "success")
        return redirect(url_for("contact"))

    return render_template("contact.html", form={})


@app.errorhandler(404)
def not_found(_):
    return render_template("404.html"), 404


if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=5000)