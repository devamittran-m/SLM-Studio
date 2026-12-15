"""SQLite storage. One file holds every project."""
import contextlib
import hashlib
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, instruction TEXT NOT NULL,
  scoring TEXT NOT NULL DEFAULT 'exact', pass_mark REAL NOT NULL DEFAULT 0.9,
  max_breaks INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS examples(
  id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  input TEXT NOT NULL, output TEXT NOT NULL, split TEXT NOT NULL CHECK(split IN ('train','test')),
  source TEXT NOT NULL, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS models(
  id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  name TEXT NOT NULL, kind TEXT NOT NULL, config TEXT NOT NULL, size_mb REAL,
  status TEXT NOT NULL DEFAULT 'ready', train_count INTEGER NOT NULL DEFAULT 0,
  log TEXT NOT NULL DEFAULT '[]', error TEXT, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs(
  id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  model_id INTEGER NOT NULL REFERENCES models(id) ON DELETE CASCADE,
  status TEXT NOT NULL DEFAULT 'running', done INTEGER NOT NULL DEFAULT 0, total INTEGER NOT NULL,
  passed INTEGER NOT NULL DEFAULT 0, scoring TEXT NOT NULL, test_hash TEXT NOT NULL,
  error TEXT, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS results(
  id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
  example_id INTEGER NOT NULL, input TEXT NOT NULL, expected TEXT NOT NULL,
  actual TEXT NOT NULL, passed INTEGER NOT NULL, ms REAL NOT NULL);
CREATE TABLE IF NOT EXISTS approvals(
  id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  run_id INTEGER NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
  reviewer TEXT NOT NULL, note TEXT NOT NULL, created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS history(
  id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  at TEXT NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL, prev TEXT NOT NULL, hash TEXT NOT NULL);
"""


def data_dir() -> Path:
    path = Path(os.environ.get("WORKBENCH_DATA") or Path.home() / ".slm-workbench")
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextlib.contextmanager
def connect():
    """Open a connection, commit on success, roll back on error, always close."""
    con = sqlite3.connect(data_dir() / "workbench.db", timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    try:
        with con:
            yield con
    finally:
        con.close()


def init():
    with connect() as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript(SCHEMA)
        # Work cannot survive a restart, so anything still marked running was interrupted.
        con.execute("UPDATE runs SET status='failed', error='The app closed before this finished.' WHERE status='running'")
        con.execute("UPDATE models SET status='failed', error='The app closed before this finished.' WHERE status='training'")


def rows(con, sql, *args):
    return [dict(r) for r in con.execute(sql, args)]


def one(con, sql, *args):
    row = con.execute(sql, args).fetchone()
    return dict(row) if row else None


def normalize(text: str) -> str:
    return " ".join(text.lower().split())


def test_hash(examples) -> str:
    """Fingerprint of a test set, so scores are only compared on the same questions."""
    body = json.dumps(sorted([e["id"], e["input"], e["output"]] for e in examples))
    return hashlib.sha256(body.encode()).hexdigest()[:16]


def _entry_hash(prev, project_id, at, action, detail):
    return hashlib.sha256(json.dumps([prev, project_id, at, action, detail]).encode()).hexdigest()


def record(con, project_id, action, detail=""):
    """Add a history entry that includes the hash of the entry before it."""
    last = one(con, "SELECT hash FROM history WHERE project_id=? ORDER BY id DESC LIMIT 1", project_id)
    prev, at = (last["hash"] if last else ""), now()
    con.execute("INSERT INTO history(project_id,at,action,detail,prev,hash) VALUES(?,?,?,?,?,?)",
                (project_id, at, action, detail, prev, _entry_hash(prev, project_id, at, action, detail)))


def history_intact(con, project_id) -> bool:
    prev = ""
    for h in rows(con, "SELECT * FROM history WHERE project_id=? ORDER BY id", project_id):
        if h["prev"] != prev or h["hash"] != _entry_hash(prev, project_id, h["at"], h["action"], h["detail"]):
            return False
        prev = h["hash"]
    return True
