"""Scribe – Besprechungen aufnehmen, mit MAI-Transcribe transkribieren, Sprecher zuordnen,
bearbeiten und als Word exportieren."""
import logging
import re
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import processing, storage
from .agenda import extract_text, parse_ics
from .config import settings
from .export_docx import build_docx
from .stitch import merge_speakers_with_same_name

logging.basicConfig(level=logging.INFO)
STATIC = Path(__file__).parent / "static"
MAX_UPLOAD = 500 * 1024 * 1024
MIME_EXT = {"webm": "webm", "ogg": "ogg", "mp4": "m4a", "mpeg": "mp3", "wav": "wav", "aac": "aac"}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    processing.resume_pending()
    yield


app = FastAPI(title="Scribe", lifespan=lifespan)


def _load(session_id: str) -> dict:
    try:
        return storage.load(session_id)
    except KeyError:
        raise HTTPException(404, "Sitzung nicht gefunden") from None


# --- Modelle ---------------------------------------------------------------------

class Participant(BaseModel):
    name: str = ""
    email: str = ""


class SessionCreate(BaseModel):
    title: str = ""
    participants: list[Participant] = []
    agenda_text: str = ""
    vocabulary: str = ""
    locale: str = ""
    calendar_event: str | None = None


class Segment(BaseModel):
    id: str
    start: float
    end: float
    speaker: str
    text: str


class Marker(BaseModel):
    index: int
    t: float


class SessionUpdate(BaseModel):
    title: str | None = None
    participants: list[Participant] | None = None
    agenda_text: str | None = None
    vocabulary: str | None = None
    agenda_markers: list[Marker] | None = None
    speakers: dict[str, dict] | None = None
    segments: list[Segment] | None = None


class SpeakerNames(BaseModel):
    names: dict[str, str] = Field(default_factory=dict)


class MarkerIn(BaseModel):
    index: int
    t: float


class FinalizeIn(BaseModel):
    elapsed: float = 0


# --- Konfiguration & Import ------------------------------------------------------

@app.get("/api/config")
def get_config():
    return {
        "model": settings.model,
        "mock": settings.mock,
        "calendar": settings.calendar_enabled,
        "scribe_mailbox": settings.scribe_mailbox if settings.calendar_enabled else "",
        "live_step": settings.live_step_s,
    }


@app.post("/api/import")
async def import_file(file: UploadFile = File(...)):
    """Importiert eine Kalendereinladung (.ics) oder eine Agenda-Datei (.docx/.pdf/.txt/.md)."""
    data = await file.read()
    name = file.filename or "datei.txt"
    try:
        if name.lower().endswith(".ics"):
            return parse_ics(data)
        return {"agenda_text": extract_text(name, data)}
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"Datei konnte nicht gelesen werden: {e}") from e


@app.get("/api/calendar/events")
async def calendar_events():
    if not settings.calendar_enabled:
        raise HTTPException(404, "Kalenderanbindung nicht konfiguriert")
    from .calendar_graph import list_events
    try:
        return await list_events()
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Kalender nicht erreichbar: {e}") from e


@app.get("/api/calendar/events/{event_id}")
async def calendar_event(event_id: str):
    if not settings.calendar_enabled:
        raise HTTPException(404, "Kalenderanbindung nicht konfiguriert")
    from .calendar_graph import get_event
    try:
        return await get_event(event_id)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Termin konnte nicht geladen werden: {e}") from e


# --- Sitzungen -------------------------------------------------------------------

@app.get("/api/sessions")
def list_sessions():
    return storage.list_sessions()


@app.post("/api/sessions")
def create_session(body: SessionCreate):
    data = body.model_dump()
    data["participants"] = [p for p in data["participants"] if p["name"].strip() or p["email"].strip()]
    return storage.new_session(data)


@app.get("/api/sessions/{session_id}")
def get_session(session_id: str):
    return _load(session_id)


@app.put("/api/sessions/{session_id}")
async def update_session(session_id: str, body: SessionUpdate):
    async with storage.lock(session_id):
        s = _load(session_id)
        upd = body.model_dump(exclude_none=True)
        if "segments" in upd and s["status"] in ("recording", "processing"):
            raise HTTPException(409, "Transkript wird noch verarbeitet")
        for key, value in upd.items():
            s[key] = value
        if "speakers" in upd or "segments" in upd:
            used = {seg["speaker"] for seg in s["segments"]}
            s["speakers"] = {k: {"name": (v.get("name") or "").strip()} for k, v in s["speakers"].items()}
            for k in used:
                s["speakers"].setdefault(k, {"name": ""})
            merge_speakers_with_same_name(s["speakers"], s["segments"])
            s["segments"].sort(key=lambda x: x["start"])
        storage.save(s)
        return s


@app.put("/api/sessions/{session_id}/speakers")
async def name_speakers(session_id: str, body: SpeakerNames):
    """Benennt Sprecher (auch während der Live-Aufnahme)."""
    async with storage.lock(session_id):
        s = _load(session_id)
        for key, name in body.names.items():
            if key in s["speakers"]:
                s["speakers"][key]["name"] = name.strip()
        if s["status"] != "recording":
            merge_speakers_with_same_name(s["speakers"], s["segments"])
        storage.save(s)
        return s


@app.post("/api/sessions/{session_id}/markers")
async def add_marker(session_id: str, body: MarkerIn):
    async with storage.lock(session_id):
        s = _load(session_id)
        markers = [m for m in s["agenda_markers"] if m["index"] != body.index]
        markers.append({"index": body.index, "t": max(0.0, body.t)})
        s["agenda_markers"] = sorted(markers, key=lambda m: m["t"])
        storage.save(s)
        return s


@app.delete("/api/sessions/{session_id}")
def delete_session(session_id: str):
    _load(session_id)
    storage.delete(session_id)
    return {"ok": True}


# --- Audio -----------------------------------------------------------------------

@app.post("/api/sessions/{session_id}/chunks")
async def upload_chunk(session_id: str, request: Request, seq: int, elapsed: float, mime: str = "audio/webm"):
    """Nimmt fortlaufende Audio-Chunks des MediaRecorders entgegen (idempotent über seq)."""
    body = await request.body()
    async with storage.lock(session_id):
        s = _load(session_id)
        if s["status"] not in ("draft", "recording"):
            raise HTTPException(409, "Aufnahme ist bereits abgeschlossen")
        live = s["live"]
        if seq < live["next_seq"]:
            return {"next_seq": live["next_seq"], "duplicate": True}
        if seq > live["next_seq"]:
            raise HTTPException(409, detail={"next_seq": live["next_seq"]})
        if live["mime"] is None:
            sub = mime.split("/")[-1].split(";")[0].strip().lower()
            live["mime"] = mime
            live["ext"] = MIME_EXT.get(sub, "webm")
        path = storage.session_dir(session_id) / "audio" / f"raw.{live['ext']}"
        with open(path, "ab") as f:
            f.write(body)
        live["next_seq"] = seq + 1
        live["elapsed"] = max(live["elapsed"], elapsed)
        s["status"] = "recording"
        s["source"] = "recording"
        s["duration"] = max(s.get("duration") or 0, elapsed)
        storage.save(s)
    processing.kick_live(session_id)
    return {"next_seq": seq + 1}


@app.post("/api/sessions/{session_id}/finalize")
async def finalize(session_id: str, body: FinalizeIn):
    async with storage.lock(session_id):
        s = _load(session_id)
        if s["status"] != "recording":
            raise HTTPException(409, "Keine laufende Aufnahme")
        s["live"]["elapsed"] = max(s["live"]["elapsed"], body.elapsed)
        s["status"] = "processing"
        s["progress"] = "Wird vorbereitet …"
        storage.save(s)
    processing.start_final(session_id)
    return {"ok": True}


@app.post("/api/sessions/{session_id}/upload")
async def upload_audio(session_id: str, file: UploadFile = File(...)):
    async with storage.lock(session_id):
        s = _load(session_id)
        if s["status"] not in ("draft", "error"):
            raise HTTPException(409, "Für diese Sitzung existiert bereits Audio")
        ext = re.sub(r"[^a-z0-9]", "", Path(file.filename or "audio.bin").suffix.lower())[:5] or "bin"
        audio_dir = storage.session_dir(session_id) / "audio"
        for old in audio_dir.glob("raw.*"):
            old.unlink()
        size = 0
        with open(audio_dir / f"raw.{ext}", "wb") as f:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD:
                    raise HTTPException(413, "Datei ist zu gross (max. 500 MB)")
                f.write(chunk)
        s.update(status="processing", source="upload", progress="Upload abgeschlossen …", error=None)
        storage.save(s)
    processing.start_final(session_id)
    return {"ok": True}


@app.post("/api/sessions/{session_id}/retry")
async def retry(session_id: str):
    async with storage.lock(session_id):
        s = _load(session_id)
        if s["status"] != "error" or processing.raw_audio_path(session_id) is None:
            raise HTTPException(409, "Nichts zu wiederholen")
        s.update(status="processing", progress="Wird erneut verarbeitet …", error=None)
        storage.save(s)
    processing.start_final(session_id)
    return {"ok": True}


@app.get("/api/sessions/{session_id}/audio")
def get_audio(session_id: str):
    _load(session_id)
    p = storage.session_dir(session_id) / "audio" / "playback.mp3"
    if not p.exists():
        raise HTTPException(404, "Audio noch nicht verfügbar")
    return FileResponse(p, media_type="audio/mpeg")


@app.get("/api/sessions/{session_id}/export.docx")
def export_docx(session_id: str):
    s = _load(session_id)
    data = build_docx(s)
    fname = re.sub(r"[^\w\- äöüÄÖÜ]", "", s.get("title") or "Transkript").strip() or "Transkript"
    return Response(
        data,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(fname)}.docx"},
    )


@app.get("/healthz")
def healthz():
    return {"ok": True}


app.mount("/", StaticFiles(directory=STATIC, html=True), name="static")
