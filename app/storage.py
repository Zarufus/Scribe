"""Einfache dateibasierte Ablage der Sitzungen (ein Verzeichnis pro Sitzung)."""
import asyncio
import json
import os
import re
import shutil
import time
import uuid
from pathlib import Path

from .config import settings

_locks: dict[str, asyncio.Lock] = {}
_ID_RE = re.compile(r"^[a-f0-9]{12}$")


def lock(session_id: str) -> asyncio.Lock:
    return _locks.setdefault(session_id, asyncio.Lock())


def session_dir(session_id: str) -> Path:
    if not _ID_RE.match(session_id):
        raise KeyError(session_id)
    return settings.data_dir / "sessions" / session_id


def new_session(data: dict) -> dict:
    sid = uuid.uuid4().hex[:12]
    d = session_dir(sid)
    (d / "audio").mkdir(parents=True, exist_ok=True)
    now = time.time()
    s = {
        "id": sid,
        "title": data.get("title") or "Besprechung",
        "created": now,
        "updated": now,
        "status": "draft",           # draft | recording | processing | ready | error
        "progress": None,
        "error": None,
        "source": None,              # recording | upload
        "participants": data.get("participants") or [],
        "agenda_text": data.get("agenda_text") or "",
        "vocabulary": data.get("vocabulary") or "",
        "locale": data.get("locale") or settings.default_locale,
        "calendar_event": data.get("calendar_event"),
        "agenda_markers": [],        # [{index, t}]
        "speakers": {},              # key -> {name}
        "segments": [],              # [{id, start, end, speaker, text}]
        "duration": 0.0,
        "live": {"committed_until": 0.0, "next_speaker": 1, "next_seq": 0, "elapsed": 0.0, "mime": None},
        "has_playback": False,
        "rev": 0,
    }
    save(s)
    return s


def load(session_id: str) -> dict:
    p = session_dir(session_id) / "session.json"
    if not p.exists():
        raise KeyError(session_id)
    return json.loads(p.read_text("utf-8"))


def save(s: dict) -> None:
    s["updated"] = time.time()
    s["rev"] = s.get("rev", 0) + 1
    d = session_dir(s["id"])
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "session.json.tmp"
    tmp.write_text(json.dumps(s, ensure_ascii=False), "utf-8")
    os.replace(tmp, d / "session.json")


def list_sessions() -> list[dict]:
    root = settings.data_dir / "sessions"
    if not root.exists():
        return []
    out = []
    for d in root.iterdir():
        try:
            s = load(d.name)
        except (KeyError, json.JSONDecodeError):
            continue
        out.append({k: s.get(k) for k in ("id", "title", "created", "updated", "status", "duration", "source")})
    out.sort(key=lambda x: x["created"], reverse=True)
    return out


def delete(session_id: str) -> None:
    shutil.rmtree(session_dir(session_id), ignore_errors=True)
    _locks.pop(session_id, None)
