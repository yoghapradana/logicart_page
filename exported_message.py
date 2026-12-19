"""Download all contact messages from the private Blob store into a CSV file.

    python export_messages.py              writes messages.csv
    python export_messages.py out.csv

Needs BLOB_READ_WRITE_TOKEN in .env (copy it from the Blob store's page in the
Vercel dashboard).
"""
import csv
import sys

import db

db.load_env()

FIELDS = ["created_at", "name", "email", "message"]


def safe(value):
    """Stop spreadsheets from running text such as =HYPERLINK(...) as a formula."""
    text = str(value or "")
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "messages.csv"
    if not db.blob_configured():
        sys.exit("Set BLOB_READ_WRITE_TOKEN in .env first.")

    rows = sorted(db.iter_messages(), key=lambda m: m.get("created_at", ""))
    with open(out, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(FIELDS)
        for m in rows:
            writer.writerow([safe(m.get(k)) for k in FIELDS])
    print(f"{len(rows)} message(s) written to {out}")


if __name__ == "__main__":
    main()