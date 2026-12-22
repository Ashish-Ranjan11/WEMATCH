"""Make an API key for a tenant.

    python scripts/new_key.py acme

Give the key to the tenant once and keep only the hash: add the second line
to WEMATCH_API_KEYS (comma separated) on the server.
"""
import hashlib
import re
import secrets
import sys


def new_key(tenant):
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", tenant):
        raise SystemExit("tenant: letters, digits, '.', '_' or '-', up to 64 characters")
    key = "wm_" + secrets.token_urlsafe(32)
    return key, f"{tenant}:{hashlib.sha256(key.encode()).hexdigest()}"


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python scripts/new_key.py <tenant>")
    key, line = new_key(sys.argv[1])
    print("key (give this to the tenant, it isn't stored):", key)
    print("add to WEMATCH_API_KEYS:", line)
