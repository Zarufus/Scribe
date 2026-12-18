"""Hintergrundverarbeitung: Live-Transkription während der Aufnahme und finale Transkription."""
import asyncio
import logging
import math
from pathlib import Path

from . import storage
from .agenda import keyword_phrases
from .audio import decode_to_wav, encode_playback, wav_compose
from .config import settings
from .stitch import Stitcher, map_speakers_by_overlap, merge_speakers_with_same_name
from .transcriber import transcribe_wav

log = logging.getLogger("scribe.processing")

_live_tasks: dict[str, asyncio.Task] = {}
_final_tasks: dict[str, asyncio.Task] = {}


def raw_audio_path(session_id: str) -> Path | None:
    d = storage.session_dir(session_id) / "audio"
    for p in sorted(d.glob("raw.*")):
        return p
    return None


def _phrases(s: dict) -> list[str]:
    return keyword_phrases(s.get("participants") or [], s.get("agenda_text") or "", s.get("vocabulary") or "")


async def transcribe_window(st: Stitcher, wav_path: Path, start: float, end: float, final: bool,
                            phrases: list[str], locale: str | None) -> list[dict]:
    """Transkribiert [start, end] und stellt kurze Referenzclips bekannter Sprecher voran
    («Stimm-Anker»), damit die Diarisierung sie über Fenster hinweg wiedererkennt."""
    anchors = st.choose_anchors(before=start, max_speakers=settings.anchor_speakers, clip_s=settings.anchor_clip_s)
    pieces = [(a0, a1) for _, a0, a1 in anchors] + [(start, end)]
    wav, timeline = wav_compose(wav_path, pieces)
    anchors_rel = [(key, timeline[i][0], timeline[i][1]) for i, (key, _, _) in enumerate(anchors)]
    result = await transcribe_wav(wav, phrases, locale, timeline)
    return st.add_window(start, end, result, final=final, anchors=anchors_rel, prefix_s=timeline[-1][0])


# --- Live ------------------------------------------------------------------------

def kick_live(session_id: str) -> None:
    t = _live_tasks.get(session_id)
    if t and not t.done():
        return
    _live_tasks[session_id] = asyncio.create_task(_live_loop(session_id))


async def _live_loop(session_id: str) -> None:
    try:
        while True:
            s = storage.load(session_id)
            live = s["live"]
            if s["status"] != "recording" or live["elapsed"] - live["committed_until"] < settings.live_step_s:
                return
            before = live["committed_until"]
            await _live_once(session_id, final=False)
            if storage.load(session_id)["live"]["committed_until"] <= before:
                return  # kein Fortschritt (z.B. Audio noch nicht dekodierbar) – beim nächsten Chunk erneut
    except Exception as e:  # noqa: BLE001
        log.exception("Live-Transkription fehlgeschlagen")
        async with storage.lock(session_id):
            s = storage.load(session_id)
            s["live"]["last_error"] = str(e)[:300]
            storage.save(s)


async def _live_once(session_id: str, final: bool) -> None:
    raw = raw_audio_path(session_id)
    if raw is None:
        return
    s = storage.load(session_id)
    wav_path = storage.session_dir(session_id) / "audio" / "live.wav"
    duration = await decode_to_wav(raw, wav_path)
    committed = s["live"]["committed_until"]
    if duration - committed < (0.5 if final else settings.live_step_s / 2):
        return
    start = max(0.0, committed - settings.live_overlap_s)
    # Während der Aufnahme schreibt nur dieser Worker Segmente – Snapshot ist daher konsistent.
    st = Stitcher(list(s["segments"]), committed, s["live"]["next_speaker"])
    added = await transcribe_window(st, wav_path, start, duration, final, _phrases(s), s.get("locale"))

    async with storage.lock(session_id):
        s = storage.load(session_id)
        live = s["live"]
        s["segments"] = st.segments
        for seg in added:
            s["speakers"].setdefault(seg["speaker"], {"name": ""})
        live["committed_until"] = st.committed_until
        live["next_speaker"] = st.next_speaker
        live.pop("last_error", None)
        s["duration"] = max(s.get("duration") or 0, duration)
        storage.save(s)


# --- Final -----------------------------------------------------------------------

def start_final(session_id: str) -> None:
    t = _final_tasks.get(session_id)
    if t and not t.done():
        return
    _final_tasks[session_id] = asyncio.create_task(_final(session_id))


async def _set_progress(session_id: str, text: str) -> None:
    async with storage.lock(session_id):
        s = storage.load(session_id)
        s["progress"] = text
        storage.save(s)


async def _final(session_id: str) -> None:
    live = _live_tasks.get(session_id)
    if live and not live.done():
        try:
            await live
        except Exception:  # noqa: BLE001
            pass
    try:
        await _final_inner(session_id)
    except Exception as e:  # noqa: BLE001
        log.exception("Finale Transkription fehlgeschlagen")
        async with storage.lock(session_id):
            s = storage.load(session_id)
            s["status"] = "error"
            s["error"] = str(e)[:500]
            s["progress"] = None
            storage.save(s)


async def _final_inner(session_id: str) -> None:
    raw = raw_audio_path(session_id)
    if raw is None:
        raise RuntimeError("Keine Audiodatei vorhanden")
    audio_dir = storage.session_dir(session_id) / "audio"
    await _set_progress(session_id, "Audio wird vorbereitet …")
    full = audio_dir / "full.wav"
    duration = await decode_to_wav(raw, full)
    if duration < 0.5:
        raise RuntimeError("Die Aufnahme enthält keine verwertbaren Audiodaten")
    await encode_playback(full, audio_dir / "playback.mp3")

    s = storage.load(session_id)
    use_final = settings.final_pass or s.get("source") == "upload" or not s.get("segments")

    if not use_final:
        # Nur den noch nicht transkribierten Rest der Live-Aufnahme verarbeiten
        await _set_progress(session_id, "Letzter Abschnitt wird transkribiert …")
        (audio_dir / "live.wav").unlink(missing_ok=True)
        await _live_once(session_id, final=True)
    else:
        phrases = _phrases(s)
        chunk, overlap = settings.final_chunk_s, settings.final_overlap_s
        parts = max(1, math.ceil((duration - overlap) / max(1.0, chunk - overlap - 2)))
        st = Stitcher()
        start, i = 0.0, 0
        while True:
            i += 1
            end = min(start + chunk, duration)
            is_last = end >= duration - 0.01
            await _set_progress(session_id, f"Transkription mit {settings.model} – Teil {i}/{max(i, parts)} …")
            await transcribe_window(st, full, start, end, is_last, phrases, s.get("locale"))
            if is_last:
                break
            start = max(start + 1.0, st.committed_until - overlap)

        async with storage.lock(session_id):
            s = storage.load(session_id)
            live_names = {k: v.get("name", "") for k, v in (s.get("speakers") or {}).items()}
            names = map_speakers_by_overlap(st.segments, s.get("segments") or [], live_names)
            speakers: dict[str, dict] = {}
            for seg in st.segments:
                speakers.setdefault(seg["speaker"], {"name": names.get(seg["speaker"], "")})
            merge_speakers_with_same_name(speakers, st.segments)
            s["segments"] = st.segments
            s["speakers"] = speakers
            storage.save(s)

    async with storage.lock(session_id):
        s = storage.load(session_id)
        s["duration"] = duration
        s["has_playback"] = True
        s["status"] = "ready"
        s["progress"] = None
        s["error"] = None
        storage.save(s)
    for name in ("live.wav", "full.wav"):
        (audio_dir / name).unlink(missing_ok=True)


def resume_pending() -> None:
    """Nach einem Neustart unterbrochene Verarbeitungen fortsetzen."""
    for info in storage.list_sessions():
        if info["status"] == "processing":
            start_final(info["id"])
