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

CREATE TABLE IF NOT EXISTS watch_pages (
    url           TEXT PRIMARY KEY,
    fingerprint   TEXT NOT NULL,
    last_checked  TEXT NOT NULL,
    last_changed  TEXT NOT NULL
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


def _same_program(conn, dedupe_key: str):
    """An opportunity whose program name contains this one's, or vice versa
    (e.g. "public benefit innovation fund" and "public benefit innovation fund pbif").
    Only for names of three or more words, so generic names like "fellowship" never merge."""
    program = dedupe_key.split("|", 1)[-1]
    if len(program.split()) < 3:
        return None
    for row in conn.execute("SELECT id, dedupe_key FROM opportunities"):
        other = row["dedupe_key"].split("|", 1)[-1]
        if len(other.split()) >= 3 and (f" {program} " in f" {other} " or f" {other} " in f" {program} "):
            return row
    return None


def upsert_opportunity(conn, *, dedupe_key, lead_url, official_url, decision, score,
                       deadline, assessment: dict, model: str) -> bool:
    """Insert or refresh an opportunity; return True if it is new."""
    # Same funder+program, or the same official page under a different name.
    existing = conn.execute(
        "SELECT id FROM opportunities WHERE dedupe_key = ? OR (official_url != '' AND "
        "rtrim(official_url, '/') = rtrim(?, '/'))", (dedupe_key, official_url),
    ).fetchone()
    if not existing:
        existing = _same_program(conn, dedupe_key)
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


def watch_page_changed(conn, url: str, fingerprint: str) -> bool:
    """Record a watchlist fetch; True if the page is new or its text changed."""
    row = conn.execute("SELECT fingerprint FROM watch_pages WHERE url = ?", (url,)).fetchone()
    if row and row["fingerprint"] == fingerprint:
        conn.execute("UPDATE watch_pages SET last_checked = ? WHERE url = ?", (now(), url))
        return False
    conn.execute(
        "INSERT INTO watch_pages (url, fingerprint, last_checked, last_changed) VALUES (?, ?, ?, ?) "
        "ON CONFLICT(url) DO UPDATE SET fingerprint=excluded.fingerprint, "
        "last_checked=excluded.last_checked, last_changed=excluded.last_changed",
        (url, fingerprint, now(), now()),
    )
    return True
