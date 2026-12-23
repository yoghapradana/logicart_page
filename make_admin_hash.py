"""Create the value for ADMIN_PASSWORD_HASH (the admin password is never stored, only this hash).

    python make_admin_hash.py
"""
import getpass
import sys

from werkzeug.security import generate_password_hash

password = getpass.getpass("New admin password (12+ characters): ")
if len(password) < 12:
    sys.exit("Please use at least 12 characters.")
if password != getpass.getpass("Repeat the password: "):
    sys.exit("The passwords do not match.")

hashed = generate_password_hash(password, method="pbkdf2:sha256")
print("\nLocal .env (keep the single quotes):")
print(f"ADMIN_PASSWORD_HASH='{hashed}'")
print("\nVercel -> Settings -> Environment Variables (paste without quotes):")
print(hashed)