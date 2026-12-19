import os
from datetime import datetime

from flask import Flask, abort, flash, redirect, render_template, request, url_for

import db

db.load_env()

# Static files live in public/. Vercel serves that folder from its CDN at the
# site root; running locally, Flask serves the same folder at "/".
app = Flask(__name__, static_folder="public", static_url_path="")

SECRET_KEY = os.environ.get("SECRET_KEY")
if not SECRET_KEY:
    raise RuntimeError(
        "SECRET_KEY is not set. Copy .env.example to .env (or add it to the Vercel project's "
        "environment variables) and set a value, e.g.\n"
        '  python -c "import secrets; print(secrets.token_hex(32))"'
    )
app.config["SECRET_KEY"] = SECRET_KEY


@app.context_processor
def inject_globals():
    return {"site": db.content("site"), "year": datetime.now().year}


def team_by_slug():
    return {m["slug"]: m for m in db.content("team")}


@app.route("/")
def home():
    return render_template(
        "index.html",
        stats=db.content("stats"),
        about=db.content("about"),
        services=db.content("services"),
        projects=db.content("projects")[:3],
        process=db.content("process"),
        tech=db.content("tech"),
        testimonials=db.content("testimonials"),
        team=db.content("team"),
    )


@app.route("/team")
def team():
    return render_template("team.html", team=db.content("team"))


@app.route("/portfolio")
def portfolio():
    projects = db.content("projects")
    categories = sorted({p["category"] for p in projects})
    return render_template(
        "portfolio.html",
        projects=projects,
        categories=categories,
        members=team_by_slug(),
    )


@app.route("/portfolio/<slug>")
def project(slug):
    projects = db.content("projects")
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

        if len(name) > 100 or len(email) > 254 or len(message) > 5000:
            flash("One of the fields is too long.", "error")
            return render_template("contact.html", form=request.form), 400

        try:
            db.save_message({"name": name, "email": email, "message": message})
        except Exception:
            app.logger.exception("Could not store contact message")
            flash(
                "Sorry, we could not send your message. Please email us at "
                f"{db.content('site')['email']} instead.",
                "error",
            )
            return render_template("contact.html", form=request.form), 500

        flash("Thanks! We received your message and will reply soon.", "success")
        return redirect(url_for("contact"))

    return render_template("contact.html", form={})


@app.errorhandler(404)
def not_found(_):
    return render_template("404.html"), 404


if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=5000)