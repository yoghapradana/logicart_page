# Logic Art site

Flask team profile and portfolio, deployed on Vercel from Git.

- Site content (team, projects, stats, ...) lives in **Vercel Global Config**. Defaults are in `data.py`.
- Contact messages are saved to a **private Vercel Blob** store.
- Static files live in `public/` (Vercel serves them from its CDN).
- A hidden **admin area** at `/02092019/` manages projects and messages (nothing on the site links to it).

## Run locally

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env        # then set SECRET_KEY
python app.py               # http://127.0.0.1:5000
```

With `GLOBAL_CONFIG` and `BLOB_READ_WRITE_TOKEN` empty, the site uses `data.py` and writes messages to `messages.jsonl`.

## Deploy (Git, no CLI)

1. Push this repo to GitHub, GitLab or Bitbucket.
2. In Vercel: **Add New > Project**, import the repo. Flask is detected from `app.py`. If `app.py` is in a subfolder, set **Root Directory** to it.
3. Add the environment variable `SECRET_KEY` (**Settings > Environment Variables**).
4. In the **Storage** tab, create a **Global Config** and a **Blob** store (set to **Private**) and connect both to the project.
5. Redeploy once, so the new variables reach a deployment.
6. Fill the content once (see below). After that, every push to the production branch redeploys; other branches get preview deployments.

## Fill or reset the content

Put the Global Config connection string (`GLOBAL_CONFIG`) and a Vercel access token (`VERCEL_API_TOKEN`, from https://vercel.com/account/tokens) in your local `.env`, then:

```bash
python seed.py --dry-run         # preview
python seed.py                   # write everything from data.py (overwrites)
python seed.py --missing-only    # only add items that do not exist yet
```

Edit items afterwards in the Vercel dashboard. Changes show up within `CONTENT_CACHE_SECONDS` (default 60). Never add `VERCEL_API_TOKEN` to the Vercel project.

## Read contact messages

Open the Blob store in the dashboard, or put `BLOB_READ_WRITE_TOKEN` in `.env` and run:

```bash
python export_messages.py        # writes messages.csv
```

## Admin area (`/02092019/`)

Type the address yourself: no page links to it. It returns 404 until you set a password.

1. Create the password hash: `python make_admin_hash.py`
2. Local: put `ADMIN_PASSWORD_HASH='...'` (single quotes) and optionally `ADMIN_USERNAME` (default `admin`) in `.env`.
3. Vercel: add the same two variables under **Settings > Environment Variables** (paste the hash without quotes), then redeploy.

What it does:

- **Projects**: add, edit, delete, reorder (the first three show on the home page), reset to the Global Config / `data.py` list. Each project has a **Media** page for photos and short videos (the first photo is the card cover) and an optional YouTube/Vimeo link shown as a player.
- **Team**: add, edit, delete, reorder members and upload their photos (initials show when there is no photo).
- **Site**: name, tagline, description, email, phone, WhatsApp number, address and social links. Links must start with `https://`. An empty WhatsApp number hides the chat button.
- **Messages**: read, mark handled, delete, reply by email, download CSV.

Photos and videos:

- Stored in the same private Blob store under `media/` (locally in `local_media/`) and shown to visitors through the site's own `/media/...` address, so the store stays private.
- Each upload must be under **4 MB**, because Vercel rejects larger requests. Photos are shrunk in the browser and again on the server, which also removes hidden data such as GPS location. JPG, PNG and WebP photos and MP4 and WebM videos are accepted; anything else is refused. For longer videos, use the YouTube/Vimeo link.
- Deleting a project, a member or a gallery item deletes its files. Resetting a list to defaults deletes the files you uploaded for it.

Where edits are saved: the private Blob store (`content/`, `media/` and `messages/`), or `content_overrides.json` and `messages.jsonl` when running locally without Blob. Admin edits win over Global Config and `data.py`, so running `seed.py` does not change a project list you edited here (use **Reset to defaults** for that). The last 20 saved versions are kept in `content/versions/`. On Vercel, a change can take up to about a minute to reach every visitor.

Changing `ADMIN_PASSWORD_HASH` or `ADMIN_USERNAME` signs everyone out. Failed logins are throttled, but each Vercel server instance counts separately, so use a long password.