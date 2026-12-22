"""Storage for listings, policies and feedback.

Uses Postgres when DATABASE_URL is set (Neon in production), otherwise a local
SQLite file, so tests and local runs need nothing extra. SQL is kept to the
subset both understand; JSON goes in TEXT columns.
"""
import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from security import current_tenant

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS listings (
        id TEXT PRIMARY KEY,
        source TEXT NOT NULL,
        board TEXT NOT NULL,
        external_id TEXT NOT NULL,
        company TEXT NOT NULL,
        title TEXT NOT NULL,
        location TEXT,
        workplace TEXT,
        employment_type TEXT,
        url TEXT,
        apply_url TEXT,
        description TEXT,
        posted_at TEXT,
        first_seen TEXT NOT NULL,
        last_seen TEXT NOT NULL,
        closed_at TEXT,
        content_hash TEXT NOT NULL,
        facts TEXT NOT NULL DEFAULT '{}'
    )""",
    "CREATE INDEX IF NOT EXISTS listings_open ON listings (closed_at, last_seen)",
    """CREATE TABLE IF NOT EXISTS listing_versions (
        listing_id TEXT NOT NULL,
        content_hash TEXT NOT NULL,
        seen_at TEXT NOT NULL,
        facts TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS board_runs (
        source TEXT NOT NULL,
        board TEXT NOT NULL,
        ran_at TEXT NOT NULL,
        ok INTEGER NOT NULL,
        listings INTEGER NOT NULL,
        error TEXT
    )""",
    # policies are per tenant; the old single-tenant `policies` table is
    # copied in as tenant "public" by Store.migrate()
    """CREATE TABLE IF NOT EXISTS tenant_policies (
        tenant TEXT NOT NULL, cid TEXT NOT NULL, body TEXT NOT NULL,
        PRIMARY KEY (tenant, cid)
    )""",
    """CREATE TABLE IF NOT EXISTS feedback (
        cid TEXT NOT NULL, oid TEXT NOT NULL, signal TEXT NOT NULL,
        reason TEXT, at TEXT NOT NULL, tenant TEXT NOT NULL DEFAULT 'public'
    )""",
]


def now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Store:
    def __init__(self, url=None, path=None):
        self.url = url if url is not None else os.environ.get("DATABASE_URL", "")
        self.path = path or os.environ.get("WEMATCH_DB", str(Path("/tmp") / "wematch_layer.db"))
        self.pg = self.url.startswith(("postgres://", "postgresql://"))
        self.lock = threading.Lock()
        with self.tx() as db:
            for stmt in SCHEMA:
                db.execute(stmt)
        self.migrate()

    def _has_table(self, db, name):
        if self.pg:
            return db.execute("SELECT 1 FROM information_schema.tables WHERE table_schema=current_schema()"
                              " AND table_name=?", (name,)).fetchone() is not None
        return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                          (name,)).fetchone() is not None

    def _has_column(self, db, table, column):
        if self.pg:
            return db.execute("SELECT 1 FROM information_schema.columns WHERE table_schema=current_schema()"
                              " AND table_name=? AND column_name=?",
                              (table, column)).fetchone() is not None
        return any(r[1] == column for r in db.execute(f"PRAGMA table_info({table})").fetchall())

    def migrate(self):
        """Bring a pre-tenant database up to date. Safe to run every startup.

        Rows written before tenants existed belong to "public". The old
        policies table is renamed rather than dropped, so nothing is lost.
        """
        with self.tx() as db:
            if not self._has_column(db, "feedback", "tenant"):
                db.execute("ALTER TABLE feedback ADD COLUMN tenant TEXT NOT NULL DEFAULT 'public'")
            if self._has_table(db, "policies"):
                db.execute("INSERT INTO tenant_policies (tenant, cid, body)"
                           " SELECT 'public', cid, body FROM policies p WHERE NOT EXISTS"
                           " (SELECT 1 FROM tenant_policies t WHERE t.tenant='public' AND t.cid=p.cid)")
                if self._has_table(db, "policies_v0"):
                    db.execute("DROP TABLE policies")
                else:
                    db.execute("ALTER TABLE policies RENAME TO policies_v0")

    @contextmanager
    def tx(self, immediate=False):
        """One transaction. immediate=True takes SQLite's write lock up front
        (BEGIN IMMEDIATE), so a read-modify-write can't interleave with another
        writer, in this process or another one."""
        if self.pg:
            import psycopg
            with psycopg.connect(self.url, autocommit=False, connect_timeout=10) as conn:
                yield _PG(conn)
        else:
            with self.lock:
                conn = sqlite3.connect(self.path, timeout=30)
                try:
                    if immediate:
                        conn.isolation_level = None
                        conn.execute("BEGIN IMMEDIATE")
                    yield conn
                    conn.commit()
                except BaseException:
                    conn.rollback()
                    raise
                finally:
                    conn.close()

    # ---------------------------------------------------------- policies
    # Policies and feedback belong to the tenant of the current request
    # (security.current_tenant(), "public" outside a request). Listings are shared.
    def get_policy(self, cid):
        with self.tx() as db:
            row = db.execute("SELECT body FROM tenant_policies WHERE tenant=? AND cid=?",
                             (current_tenant(), cid)).fetchone()
        return json.loads(row[0]) if row else None

    def put_policy(self, cid, body):
        self.update_policy(cid, lambda stored: body)

    def update_policy(self, cid, change, feedback=None):
        """Read, change and write one policy in a single transaction.

        change(stored body or None) returns the body to save. Two writers on
        the same candidate queue up instead of both reading the old body and
        the second one wiping out the first (a lost rejection would send a
        pick the candidate already turned down). SQLite takes the write lock
        with BEGIN IMMEDIATE; Postgres takes a transaction-scoped advisory
        lock on (tenant, cid), which also covers a candidate with no row yet,
        and then locks the row with SELECT ... FOR UPDATE.

        feedback=(oid, signal, reason) adds the history row in the same
        transaction. Returns the saved body.
        """
        tenant = current_tenant()
        with self.tx(immediate=True) as db:
            if self.pg:
                db.execute("SELECT pg_advisory_xact_lock(hashtext(?))", (f"policy|{tenant}|{cid}",))
                row = db.execute("SELECT body FROM tenant_policies WHERE tenant=? AND cid=? FOR UPDATE",
                                 (tenant, cid)).fetchone()
            else:
                row = db.execute("SELECT body FROM tenant_policies WHERE tenant=? AND cid=?",
                                 (tenant, cid)).fetchone()
            body = change(json.loads(row[0]) if row else None)
            db.execute("DELETE FROM tenant_policies WHERE tenant=? AND cid=?", (tenant, cid))
            db.execute("INSERT INTO tenant_policies (tenant, cid, body) VALUES (?,?,?)",
                       (tenant, cid, json.dumps(body)))
            if feedback:
                oid, signal, reason = feedback
                db.execute("INSERT INTO feedback (cid, oid, signal, reason, at, tenant) VALUES (?,?,?,?,?,?)",
                           (cid, oid, signal, reason, now(), tenant))
        return body

    def add_feedback(self, cid, oid, signal, reason):
        with self.tx() as db:
            db.execute("INSERT INTO feedback (cid, oid, signal, reason, at, tenant) VALUES (?,?,?,?,?,?)",
                       (cid, oid, signal, reason, now(), current_tenant()))

    def history(self, cid):
        with self.tx() as db:
            rows = db.execute("SELECT oid, signal, reason, at FROM feedback WHERE tenant=? AND cid=? ORDER BY at",
                              (current_tenant(), cid)).fetchall()
        return [dict(zip(("opportunity_id", "signal", "reason", "at"), r)) for r in rows]

    # ---------------------------------------------------------- listings
    def upsert_board(self, source, board, listings, extract):
        """Save one board's current listings. Returns counts.

        A listing that disappears from a board we fetched successfully is
        marked closed; it reopens if it comes back.
        """
        seen_at = now()
        counts = {"new": 0, "changed": 0, "unchanged": 0, "closed": 0, "reopened": 0}
        with self.tx() as db:
            existing = {r[0]: (r[1], r[2]) for r in db.execute(
                "SELECT id, content_hash, closed_at FROM listings WHERE source=? AND board=?",
                (source, board)).fetchall()}
            for item in listings:
                lid = item["id"]
                if lid not in existing:
                    facts = extract(item)
                    db.execute(
                        "INSERT INTO listings (id, source, board, external_id, company, title, location, workplace,"
                        " employment_type, url, apply_url, description, posted_at, first_seen, last_seen,"
                        " closed_at, content_hash, facts) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (lid, source, board, item["external_id"], item["company"], item["title"],
                         item.get("location"), item.get("workplace"), item.get("employment_type"),
                         item.get("url"), item.get("apply_url"), item.get("description"),
                         item.get("posted_at"), seen_at, seen_at, None, item["content_hash"],
                         json.dumps(facts)))
                    db.execute("INSERT INTO listing_versions VALUES (?,?,?,?)",
                               (lid, item["content_hash"], seen_at, json.dumps(facts)))
                    counts["new"] += 1
                    continue
                old_hash, closed_at = existing[lid]
                if closed_at:
                    counts["reopened"] += 1
                if old_hash != item["content_hash"]:
                    facts = extract(item)
                    db.execute(
                        "UPDATE listings SET title=?, location=?, workplace=?, employment_type=?, url=?,"
                        " apply_url=?, description=?, posted_at=?, last_seen=?, closed_at=NULL,"
                        " content_hash=?, facts=? WHERE id=?",
                        (item["title"], item.get("location"), item.get("workplace"),
                         item.get("employment_type"), item.get("url"), item.get("apply_url"),
                         item.get("description"), item.get("posted_at"), seen_at,
                         item["content_hash"], json.dumps(facts), lid))
                    db.execute("INSERT INTO listing_versions VALUES (?,?,?,?)",
                               (lid, item["content_hash"], seen_at, json.dumps(facts)))
                    counts["changed"] += 1
                else:
                    db.execute("UPDATE listings SET last_seen=?, closed_at=NULL WHERE id=?", (seen_at, lid))
                    counts["unchanged"] += 1
            current = {i["id"] for i in listings}
            for lid, (_, closed_at) in existing.items():
                if lid not in current and not closed_at:
                    db.execute("UPDATE listings SET closed_at=? WHERE id=?", (seen_at, lid))
                    counts["closed"] += 1
            db.execute("INSERT INTO board_runs VALUES (?,?,?,?,?,?)",
                       (source, board, seen_at, 1, len(listings), None))
        return counts

    def board_failed(self, source, board, error):
        with self.tx() as db:
            db.execute("INSERT INTO board_runs VALUES (?,?,?,?,?,?)",
                       (source, board, now(), 0, 0, str(error)[:500]))

    def open_listings(self, limit=2000):
        with self.tx() as db:
            rows = db.execute(
                "SELECT id, source, board, company, title, location, workplace, employment_type, url,"
                " apply_url, description, posted_at, first_seen, last_seen, facts FROM listings"
                " WHERE closed_at IS NULL ORDER BY last_seen DESC LIMIT ?", (limit,)).fetchall()
        keys = ("id", "source", "board", "company", "title", "location", "workplace", "employment_type",
                "url", "apply_url", "description", "posted_at", "first_seen", "last_seen", "facts")
        out = []
        for r in rows:
            d = dict(zip(keys, r))
            d["facts"] = json.loads(d["facts"] or "{}")
            out.append(d)
        return out

    def stats(self):
        with self.tx() as db:
            total = db.execute("SELECT COUNT(*) FROM listings").fetchone()[0]
            open_ = db.execute("SELECT COUNT(*) FROM listings WHERE closed_at IS NULL").fetchone()[0]
            last = db.execute("SELECT MAX(ran_at) FROM board_runs WHERE ok=1").fetchone()[0]
        return {"listings": total, "open": open_, "last_collected": last}


class _PG:
    """Lets the sqlite-style `?` SQL above run on psycopg."""

    def __init__(self, conn):
        self.conn = conn

    def execute(self, sql, params=()):
        return self.conn.execute(sql.replace("?", "%s"), params)
