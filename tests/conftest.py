import os

import pytest

# tests never call real job boards
os.environ.setdefault("WEMATCH_COLLECT", "0")
# and never pick up a developer's local .env
os.environ.setdefault("WEMATCH_ENV_FILE", "")


@pytest.fixture(autouse=True)
def _fresh_rate_limits():
    # every TestClient request comes from the same client ("testclient"),
    # so without this the suite would run into the public rate limit
    from security import reset_limits
    reset_limits()
    yield
