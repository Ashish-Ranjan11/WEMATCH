import os

# tests never call real job boards
os.environ.setdefault("WEMATCH_COLLECT", "0")
