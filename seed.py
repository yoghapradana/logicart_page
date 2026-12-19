"""Write the default site content from data.py into Vercel Global Config.

    python seed.py                  create or overwrite every item
    python seed.py --missing-only   only create items that do not exist yet
    python seed.py --dry-run        show what would be written, change nothing

Run it locally. It needs, in .env (never add these two to the Vercel project):
    GLOBAL_CONFIG     connection string (or set GLOBAL_CONFIG_ID instead)
    VERCEL_API_TOKEN  a Vercel access token, https://vercel.com/account/tokens
    VERCEL_TEAM_ID    only if the Global Config belongs to a team

All items are sent in ONE API call, which counts as one Global Config write
(the Hobby plan includes 250 writes per month).
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.parse

import db

db.load_env()

STORE_LIMIT = 1_000_000  # bytes


def _api(method, path, token, team, payload=None):
    query = f"?teamId={urllib.parse.quote(team)}" if team else ""
    return db._request(
        method,
        f"{db.API_BASE}/v1/global-config/{path}{query}",
        {"Authorization": f"Bearer {token}"},
        payload,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--missing-only", action="store_true", help="do not overwrite existing items")
    parser.add_argument("--dry-run", action="store_true", help="print the plan without writing")
    args = parser.parse_args()

    conn = db._connection()
    config_id = os.environ.get("GLOBAL_CONFIG_ID") or (conn[1] if conn else "")
    token = os.environ.get("VERCEL_API_TOKEN", "")
    team = os.environ.get("VERCEL_TEAM_ID", "")

    if not config_id:
        sys.exit("Set GLOBAL_CONFIG (connection string) or GLOBAL_CONFIG_ID in .env first.")
    if not token:
        sys.exit("Set VERCEL_API_TOKEN in .env (create one at https://vercel.com/account/tokens).")

    items = dict(db.DEFAULTS)
    operation = "upsert"

    try:
        if args.missing_only:
            existing = _api("GET", f"{config_id}/items", token, team)
            if isinstance(existing, list):  # [{"key": ..., "value": ...}, ...]
                existing = {i["key"]: i.get("value") for i in existing}
            items = {k: v for k, v in items.items() if k not in (existing or {})}
            operation = "create"

        total = sum(len(json.dumps(v)) for v in items.values())
        for key, value in items.items():
            print(f"  {key:<13} {len(json.dumps(value)):>6} bytes")
        if not items:
            print("Nothing to write: every item already exists.")
            return
        print(f"{len(items)} item(s), {total} bytes ({operation})")
        if total > STORE_LIMIT:
            sys.exit("Content is larger than the 1 MB Global Config limit.")
        if args.dry_run:
            print("Dry run: nothing written.")
            return

        body = {"items": [{"operation": operation, "key": k, "value": v} for k, v in items.items()]}
        result = _api("PATCH", f"{config_id}/items", token, team, body)
        print("Done:", result)
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:500]
        sys.exit(f"Vercel API error {exc.code}: {detail}")
    except urllib.error.URLError as exc:
        sys.exit(f"Could not reach the Vercel API: {exc.reason}")


if __name__ == "__main__":
    main()