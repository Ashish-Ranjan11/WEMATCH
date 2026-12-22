"""The benchmark sets double as regression tests once they've had their blind run."""
import pytest

from reliability.run import main


@pytest.mark.parametrize("name", ["cases.json", "heldout.json", "heldout2.json", "heldout3.json"])
def test_no_regressions(name):
    s = main(name)
    assert s["wematch_errors"] == 0, s["wematch_by_type"]
    assert s["baseline_errors"] > 0
