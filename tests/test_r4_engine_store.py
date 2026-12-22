"""Round 4 storage fixes: policy writes are one read-modify-write transaction,
and feedback lists are deduped and capped at the newest 500."""
import json
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

import layer_api
import mcp_server
import rectify_api
from layer import (FEEDBACK_CAP, CandidatePolicy, EvaluateRequest, FeedbackRequest, PolicyStore, capped, evaluate,
                   load_policy)
from pitch_app import app
from store import Store


def reject(store, cid, oid, title=None):
    return store.feedback(FeedbackRequest(candidate_id=cid, opportunity_id=oid, signal="rejected", title=title))


# ----------------------------------------------------------- concurrency

def test_forty_concurrent_rejections_are_all_kept(tmp_path):
    store = PolicyStore(path=str(tmp_path / "c.db"))
    ids = [f"job-{i}" for i in range(40)]
    with ThreadPoolExecutor(16) as pool:
        list(pool.map(lambda oid: reject(store, "c", oid), ids))
    assert sorted(store.get("c").rejected_ids) == sorted(ids)
    assert len(store.history("c")) == 40


def test_concurrent_rejections_across_separate_store_objects(tmp_path):
    # two stores on one file share no Python lock; BEGIN IMMEDIATE still serialises them
    path = str(tmp_path / "c2.db")
    a, b = PolicyStore(path=path), PolicyStore(path=path)
    ids = [f"job-{i}" for i in range(40)]
    with ThreadPoolExecutor(16) as pool:
        list(pool.map(lambda i: reject(a if i % 2 else b, "c", ids[i]), range(40)))
    assert sorted(a.get("c").rejected_ids) == sorted(ids)


def test_puts_racing_feedback_lose_nothing(tmp_path):
    store = PolicyStore(path=str(tmp_path / "race.db"))
    ids = [f"job-{i}" for i in range(40)]

    def put(i):
        store.put(CandidatePolicy(candidate_id="r", remote_only=bool(i % 2), skills=[f"s{i}"]))

    with ThreadPoolExecutor(16) as pool:
        futs = [pool.submit(reject, store, "r", oid) for oid in ids] + [pool.submit(put, i) for i in range(40)]
        for f in futs:
            f.result()
    got = store.get("r")
    assert sorted(got.rejected_ids) == sorted(ids)
    assert len(got.skills) == 1


def test_feedback_landing_inside_a_put_is_not_overwritten(tmp_path):
    """The PUT is paused between its read and its write while a rejection is
    sent. With one transaction the rejection waits for the PUT and then
    applies on top of it, instead of the PUT writing back the old lists."""
    store = PolicyStore(path=str(tmp_path / "p.db"))
    store.put(CandidatePolicy(candidate_id="r"))
    inside, release = threading.Event(), threading.Event()
    real = store.db.update_policy

    def slow_update(cid, change, feedback=None):
        def paused(stored):
            if threading.current_thread().name == "putter":
                inside.set()
                release.wait(5)
            return change(stored)
        return real(cid, paused, feedback)

    store.db.update_policy = slow_update
    t = threading.Thread(target=lambda: store.put(CandidatePolicy(candidate_id="r", remote_only=True)), name="putter")
    t.start()
    assert inside.wait(5)
    fb = threading.Thread(target=lambda: reject(store, "r", "job-7", "Acme — ML Intern"))
    fb.start()
    fb.join(0.3)
    assert fb.is_alive()  # waiting for the PUT's transaction
    release.set()
    t.join(5)
    fb.join(5)
    got = store.get("r")
    assert got.remote_only is True
    assert got.rejected_ids == ["job-7"]


def test_two_feedbacks_interleaved_both_kept(tmp_path):
    store = PolicyStore(path=str(tmp_path / "f.db"))
    with ThreadPoolExecutor(2) as pool:
        pool.submit(reject, store, "r", "job-1").result()
        pool.submit(store.feedback, FeedbackRequest(candidate_id="r", opportunity_id="job-2", signal="applied")).result()
    got = store.get("r")
    assert got.rejected_ids == ["job-1"] and got.applied_ids == ["job-2"]


def test_http_concurrent_feedback_and_puts(tmp_path, monkeypatch):
    s = PolicyStore(path=str(tmp_path / "http.db"))
    for mod in (layer_api, rectify_api, mcp_server):
        monkeypatch.setattr(mod, "store", s)
    monkeypatch.setenv("WEMATCH_RATE_PUBLIC", "100000")
    ids = [f"job-{i}" for i in range(40)]
    with TestClient(app) as c:
        def fb(oid):
            return c.post("/v1/feedback", json={"candidate_id": "h", "opportunity_id": oid,
                                                "signal": "rejected"}).status_code

        def put(i):
            return c.put("/v1/candidates/h/policy", json={"remote_only": bool(i % 2)}).status_code
        with ThreadPoolExecutor(16) as pool:
            futs = [pool.submit(fb, oid) for oid in ids] + [pool.submit(put, i) for i in range(40)]
            codes = [f.result() for f in futs]
        assert set(codes) == {200}
        got = c.get("/v1/candidates/h/policy").json()
    assert sorted(got["rejected_ids"]) == sorted(ids)


def test_a_failed_change_rolls_back(tmp_path):
    db = Store(url="", path=str(tmp_path / "rb.db"))
    db.put_policy("x", {"candidate_id": "x", "remote_only": True})

    def boom(stored):
        raise RuntimeError("no")
    with pytest.raises(RuntimeError):
        db.update_policy("x", boom, feedback=("o", "rejected", ""))
    assert db.get_policy("x")["remote_only"] is True
    assert db.history("x") == []


def test_feedback_row_and_policy_are_one_transaction(tmp_path):
    db = Store(url="", path=str(tmp_path / "one.db"))
    db.update_policy("x", lambda stored: {"candidate_id": "x"}, feedback=("o1", "rejected", "meh"))
    assert db.history("x")[0]["opportunity_id"] == "o1"
    assert db.get_policy("x") == {"candidate_id": "x"}


def test_postgres_path_locks_before_reading(monkeypatch, tmp_path):
    """Without a Postgres server: check the SQL the Postgres branch sends."""
    db = Store(url="", path=str(tmp_path / "pg.db"))
    sent = []

    class Cursor:
        def __init__(self, row=None):
            self.row = row

        def fetchone(self):
            return self.row

    class FakePG:
        def execute(self, sql, params=()):
            sent.append(sql)
            if sql.startswith("SELECT body"):
                return Cursor((json.dumps({"candidate_id": "x", "rejected_ids": ["a"]}),))
            return Cursor()

    @contextmanager
    def tx(immediate=False):
        assert immediate
        yield FakePG()

    db.pg = True
    monkeypatch.setattr(db, "tx", tx)
    seen = {}
    db.update_policy("x", lambda stored: seen.setdefault("stored", stored) and {**stored, "rejected_ids": ["a", "b"]},
                     feedback=("b", "rejected", ""))
    assert sent[0].startswith("SELECT pg_advisory_xact_lock(")
    assert sent[1].startswith("SELECT body") and sent[1].rstrip().endswith("FOR UPDATE")
    assert any(s.startswith("INSERT INTO tenant_policies") for s in sent)
    assert any(s.startswith("INSERT INTO feedback") for s in sent)
    assert seen["stored"]["rejected_ids"] == ["a"]


def test_sqlite_update_takes_the_write_lock_up_front(tmp_path):
    path = str(tmp_path / "lock.db")
    db = Store(url="", path=path)
    inside, release = threading.Event(), threading.Event()

    def hold(stored):
        inside.set()
        release.wait(5)
        return {"candidate_id": "x"}
    t = threading.Thread(target=lambda: db.update_policy("x", hold))
    t.start()
    assert inside.wait(5)
    other = sqlite3.connect(path, timeout=0.1)
    with pytest.raises(sqlite3.OperationalError):
        other.execute("BEGIN IMMEDIATE")
    other.close()
    release.set()
    t.join(5)


# ----------------------------------------------------------- the 500 cap

def test_501_rejections_keep_the_candidate_usable(tmp_path):
    store = PolicyStore(path=str(tmp_path / "cap.db"))
    for i in range(FEEDBACK_CAP + 5):
        reject(store, "cap", f"o{i}", f"Company{i} — ML Intern")
    got = store.get("cap")
    assert len(got.rejected_ids) == FEEDBACK_CAP
    assert got.rejected_ids[0] == "o5" and got.rejected_ids[-1] == f"o{FEEDBACK_CAP + 4}"
    assert len(got.rejected_fingerprints) <= FEEDBACK_CAP and len(got.rejected_signatures) <= FEEDBACK_CAP
    out = evaluate(EvaluateRequest(candidate_id="cap", picks=[{"id": f"o{FEEDBACK_CAP + 4}", "title": "x"},
                                                              {"id": "new", "title": "Acme — ML Intern"}]),
                   store=store, reader=None)
    by_id = {d["id"]: d["decision"] for d in out["decisions"]}
    assert by_id[f"o{FEEDBACK_CAP + 4}"] == "suppress"
    store.put(CandidatePolicy(candidate_id="cap", remote_only=True))
    assert store.get("cap").remote_only is True


def test_501_rejections_over_http(tmp_path, monkeypatch):
    s = PolicyStore(path=str(tmp_path / "cap_http.db"))
    for mod in (layer_api, rectify_api, mcp_server):
        monkeypatch.setattr(mod, "store", s)
    for i in range(FEEDBACK_CAP + 1):
        s.feedback(FeedbackRequest(candidate_id="cap3", opportunity_id=f"o{i}", signal="rejected"))
    with TestClient(app) as c:
        assert c.get("/v1/candidates/cap3/policy").status_code == 200
        r = c.post("/v1/feedback", json={"candidate_id": "cap3", "opportunity_id": "o-last", "signal": "rejected"})
        assert r.status_code == 200
        r = c.post("/v1/evaluate", json={"candidate_id": "cap3", "picks": [{"id": "o-last", "title": "t"}]})
        assert r.status_code == 200 and r.json()["decisions"][0]["decision"] == "suppress"
        assert c.put("/v1/candidates/cap3/policy", json={"remote_only": True}).status_code == 200


def test_repeat_feedback_is_not_duplicated(tmp_path):
    store = PolicyStore(path=str(tmp_path / "dup.db"))
    for _ in range(3):
        reject(store, "d", "job-1", "Acme — ML Intern")
        store.feedback(FeedbackRequest(candidate_id="d", opportunity_id="job-2", signal="applied"))
    got = store.get("d")
    assert got.rejected_ids == ["job-1"] and got.applied_ids == ["job-2"]
    assert len(got.rejected_fingerprints) == 1
    assert len(store.history("d")) == 6  # the history keeps every signal


def test_a_repeated_rejection_moves_to_the_newest_end(tmp_path):
    store = PolicyStore(path=str(tmp_path / "mv.db"))
    for oid in ("a", "b", "a"):
        reject(store, "m", oid)
    assert store.get("m").rejected_ids == ["b", "a"]


def test_oversized_stored_lists_are_trimmed_on_load(tmp_path):
    db = Store(url="", path=str(tmp_path / "old.db"))
    ids = [f"o{i}" for i in range(700)] + ["o1", "o2"]
    db.put_policy("old", {"candidate_id": "old", "rejected_ids": ids, "applied_ids": ["x"] * 900,
                          "floors": {"ai_research": 12000}})
    store = PolicyStore(store=db)
    got = store.get("old")
    assert len(got.rejected_ids) == FEEDBACK_CAP and got.rejected_ids[-1] == "o699"
    assert got.applied_ids == ["x"]
    assert got.floors.ai_research == 12000 and "ai_research" in got.floors.model_fields_set
    store.put(CandidatePolicy(candidate_id="old", remote_only=True))
    assert len(db.get_policy("old")["rejected_ids"]) == FEEDBACK_CAP


def test_capped_and_load_policy_helpers():
    assert capped(["a", "b", "a", None, 3, "c"]) == ["a", "b", "c"]
    assert capped(None) == []
    assert len(capped([str(i) for i in range(1000)])) == FEEDBACK_CAP
    assert load_policy(None, "z").candidate_id == "z"
    assert load_policy({"candidate_id": "z", "rejected_ids": None}, "z").rejected_ids == []
