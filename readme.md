# Logic Art site

Flask team profile and portfolio, deployed on Vercel from Git.

- Site content (team, projects, stats, ...) lives in **Vercel Global Config**. Defaults are in `data.py`.
- Contact messages are saved to a **private Vercel Blob** store.
- Static files live in `public/` (Vercel serves them from its CDN).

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