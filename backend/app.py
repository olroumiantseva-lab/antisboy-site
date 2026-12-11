"""Receive antisboy.ru leads and store them in a private local SQLite database."""

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import UUID

ORIGIN = "https://antisboy.ru"
VERSION = "2026-12-11"
MAX_BODY = 24 * 1024
FIELDS = {
    "name": (2, 120),
    "company": (0, 160),
    "contact": (5, 180),
    "contact_method": (1, 40),
    "contact_time": (0, 160),
    "details": (0, 2000),
}
METHODS = {"Telegram", "Телефонный звонок", "WhatsApp", "Электронная почта"}


def application(environ, start_response):
    def respond(status, body=None):
        headers = [("Cache-Control", "no-store"), ("Vary", "Origin")]
        if environ.get("HTTP_ORIGIN") == ORIGIN:
            headers += [
                ("Access-Control-Allow-Origin", ORIGIN),
                ("Access-Control-Allow-Methods", "POST, OPTIONS"),
                ("Access-Control-Allow-Headers", "Content-Type"),
            ]
        if body is None:
            start_response(status, headers)
            return []
        headers.append(("Content-Type", "application/json; charset=utf-8"))
        start_response(status, headers)
        return [json.dumps(body, ensure_ascii=False).encode("utf-8")]

    if environ["PATH_INFO"] != "/submit":
        return respond("404 Not Found", {"ok": False})
    if environ.get("HTTP_ORIGIN") != ORIGIN:
        return respond("403 Forbidden", {"ok": False})
    if environ["REQUEST_METHOD"] == "OPTIONS":
        return respond("204 No Content")
    if environ["REQUEST_METHOD"] != "POST":
        return respond("405 Method Not Allowed", {"ok": False})
    if environ.get("CONTENT_TYPE", "").split(";", 1)[0].strip().lower() != "application/json":
        return respond("415 Unsupported Media Type", {"ok": False})

    try:
        size = int(environ.get("CONTENT_LENGTH") or "0")
        if not 0 < size <= MAX_BODY:
            raise ValueError
        data = json.loads(environ["wsgi.input"].read(size))
        if not isinstance(data, dict):
            raise ValueError
        if data.get("website"):
            return respond("200 OK", {"ok": True})
        if data.get("consent") is not True or data.get("consent_version") != VERSION:
            raise ValueError
        token = str(UUID(data["request_id"], version=None))
        values = {key: data.get(key, "") for key in FIELDS}
        if any(not isinstance(value, str) or "\x00" in value for value in values.values()):
            raise ValueError
        values = {key: value.strip() for key, value in values.items()}
        if any(not low <= len(values[key]) <= high for key, (low, high) in FIELDS.items()):
            raise ValueError
        if values["contact_method"] not in METHODS:
            raise ValueError
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return respond("400 Bad Request", {"ok": False, "error": "Проверьте поля и согласие"})

    try:
        database = Path(os.environ["ANTISBOY_LEADS_DB"])
        if not database.is_absolute() or database.is_relative_to(Path(__file__).resolve().parents[1]):
            raise ValueError("Database must be outside the deployed source tree")
        with closing(sqlite3.connect(database)) as conn, conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS leads (
                    request_id TEXT PRIMARY KEY NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    name TEXT NOT NULL,
                    company TEXT NOT NULL,
                    contact TEXT NOT NULL,
                    contact_method TEXT NOT NULL,
                    contact_time TEXT NOT NULL,
                    details TEXT NOT NULL,
                    consent_version TEXT NOT NULL
                )
            """)
            conn.execute("""
                INSERT INTO leads (request_id, name, company, contact, contact_method,
                                   contact_time, details, consent_version)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(request_id) DO NOTHING
            """, (token, *values.values(), VERSION))
    except (KeyError, ValueError, sqlite3.Error):
        print("ANTISBOY lead storage unavailable", file=environ["wsgi.errors"])
        return respond("503 Service Unavailable", {"ok": False})
    return respond("200 OK", {"ok": True})
