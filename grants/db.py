"""SQLite storage: every search hit (leads) and every qualified opportunity."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
    url           TEXT PRIMARY KEY,
    source        TEXT NOT NULL,          -- linkedin | web
    query         TEXT NOT NULL,
    title         TEXT NOT NULL,
    snippet       TEXT NOT NULL,
    first_seen    TEXT NOT NULL,
    status        TEXT NOT NULL,          -- new | filtered_out | triaged_out | promoted | error
    triage_json   TEXT,
    note          TEXT
);

CREATE TABLE IF NOT EXISTS opportunities (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    dedupe_key     TEXT UNIQUE NOT NULL,  -- funder|program, normalised
    lead_url       TEXT NOT NULL,
    official_url   TEXT NOT NULL,
    stage          TEXT NOT NULL,         -- Discovered | Qualified | Shaping call | ... (matches the Sheet)
    decision       TEXT NOT NULL,         -- Go | Watch | Pass (suggested; a person confirms)
    score          INTEGER NOT NULL,
    deadline       TEXT NOT NULL,
    assessment_json TEXT NOT NULL,
    model          TEXT NOT NULL,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    at         TEXT NOT NULL,
    kind       TEXT NOT NULL,
    detail     TEXT NOT NULL
);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def log(conn: sqlite3.Connection, kind: str, detail: dict | str) -> None:
    text = detail if isinstance(detail, str) else json.dumps(detail)
    conn.execute("INSERT INTO events (at, kind, detail) VALUES (?, ?, ?)", (now(), kind, text))


def insert_lead(conn, *, url, source, query, title, snippet) -> bool:
    """Insert a new lead; return False if this URL was seen before."""
    cur = conn.execute(
        "INSERT OR IGNORE INTO leads (url, source, query, title, snippet, first_seen, status) "
        "VALUES (?, ?, ?, ?, ?, ?, 'new')",
        (url, source, query, title, snippet, now()),
    )
    return cur.rowcount == 1


def set_lead_status(conn, url: str, status: str, *, triage: dict | None = None, note: str = "") -> None:
    conn.execute(
        "UPDATE leads SET status = ?, triage_json = COALESCE(?, triage_json), note = ? WHERE url = ?",
        (status, json.dumps(triage) if triage else None, note, url),
    )


def upsert_opportunity(conn, *, dedupe_key, lead_url, official_url, decision, score,
                       deadline, assessment: dict, model: str) -> bool:
    """Insert or refresh an opportunity; return True if it is new."""
    existing = conn.execute(
        "SELECT id FROM opportunities WHERE dedupe_key = ?", (dedupe_key,)
    ).fetchone()
    payload = json.dumps(assessment)
    if existing:
        conn.execute(
            "UPDATE opportunities SET official_url=?, score=?, deadline=?, assessment_json=?, "
            "model=?, updated_at=? WHERE id=?",
            (official_url, score, deadline, payload, model, now(), existing["id"]),
        )
        return False
    conn.execute(
        "INSERT INTO opportunities (dedupe_key, lead_url, official_url, stage, decision, score, "
        "deadline, assessment_json, model, created_at, updated_at) "
        "VALUES (?, ?, ?, 'Qualified', ?, ?, ?, ?, ?, ?, ?)",
        (dedupe_key, lead_url, official_url, decision, score, deadline, payload, model, now(), now()),
    )
    return True
