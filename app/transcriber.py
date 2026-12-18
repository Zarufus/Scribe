"""Client für MAI-Transcribe über die Azure Speech Fast-Transcription-API."""
import asyncio
import json
import logging
import random

import httpx

from .config import settings

log = logging.getLogger("scribe.transcriber")

_credential = None


async def _auth_headers() -> dict:
    if settings.speech_key:
        return {"Ocp-Apim-Subscription-Key": settings.speech_key}
    global _credential
    if _credential is None:
        from azure.identity.aio import DefaultAzureCredential
        _credential = DefaultAzureCredential()
    token = await _credential.get_token("https://cognitiveservices.azure.com/.default")
    return {"Authorization": f"Bearer {token.token}"}


def _phrase_limit() -> int:
    # MAI-Transcribe-2.5: bis 10'000 Wörter, MAI-Transcribe-2: bis 200 Keywords
    return 2000 if "2.5" in settings.model else 200


def build_definition(phrases: list[str], locale: str | None, diarize: bool = True) -> dict:
    definition: dict = {
        "enhancedMode": {
            "enabled": True,
            "model": settings.model,
            "modelOptions": {"timestamps": "segment", "transcribeStyle": settings.style},
        },
    }
    if diarize:
        definition["diarization"] = {"enabled": True}
    if phrases:
        definition["phraseList"] = {"phrases": phrases[: _phrase_limit()]}
    if locale:
        definition["locales"] = [locale]
    return definition


def parse_response(data: dict) -> list[dict]:
    """Wandelt die API-Antwort in Phrasen {start, end, speaker, text} (Sekunden, relativ) um."""
    out = []
    for p in data.get("phrases") or []:
        text = (p.get("text") or "").strip()
        if not text:
            continue
        start = (p.get("offsetMilliseconds") or 0) / 1000.0
        dur = (p.get("durationMilliseconds") or 0) / 1000.0
        speaker = p.get("speaker")
        out.append({
            "start": start,
            "end": start + max(dur, 0.01),
            "speaker": int(speaker) if speaker is not None else 0,
            "text": text,
        })
    out.sort(key=lambda x: x["start"])
    return out


async def transcribe_wav(wav: bytes, phrases: list[str], locale: str | None,
                         timeline: list[tuple[float, float, float]] | None = None) -> list[dict]:
    """Transkribiert WAV-Audio. timeline [(rel_start, rel_end, abs_start)] wird nur vom Mock genutzt."""
    if settings.mock:
        return _mock_transcribe(timeline or [(0.0, len(wav) / 32000.0, 0.0)])

    url = f"{settings.speech_endpoint}/speechtotext/transcriptions:transcribe?api-version={settings.api_version}"
    definition = json.dumps(build_definition(phrases, locale))
    attempt = 0
    async with httpx.AsyncClient(timeout=httpx.Timeout(900.0, connect=30.0)) as client:
        while True:
            attempt += 1
            headers = await _auth_headers()
            try:
                resp = await client.post(
                    url,
                    headers=headers,
                    files={"audio": ("audio.wav", wav, "audio/wav")},
                    data={"definition": definition},
                )
            except httpx.HTTPError as e:
                if attempt >= 5:
                    raise RuntimeError(f"Verbindung zu Azure Speech fehlgeschlagen: {e}") from e
                await asyncio.sleep(2 ** attempt + random.random())
                continue
            if resp.status_code == 200:
                return parse_response(resp.json())
            if resp.status_code in (429, 500, 502, 503, 504) and attempt < 5:
                retry_after = float(resp.headers.get("Retry-After", 0) or 0)
                await asyncio.sleep(max(retry_after, 2 ** attempt + random.random()))
                continue
            raise RuntimeError(f"Azure Speech Fehler {resp.status_code}: {resp.text[:500]}")


# --- Mock für lokale Entwicklung -------------------------------------------------

_MOCK_SENTENCES = [
    "Guten Tag zusammen, dann starten wir mit dem ersten Traktandum.",
    "Danke. Ich habe die Unterlagen vorab verschickt.",
    "Kurze Frage dazu: Sind die Zahlen schon definitiv?",
    "Ja, die Zahlen sind von der Buchhaltung bestätigt.",
    "Dann schlage ich vor, dass wir das so verabschieden.",
    "Einverstanden. Gibt es Einwände?",
    "Keine Einwände von meiner Seite.",
    "Gut, dann gehen wir zum nächsten Punkt über.",
]


def _mock_transcribe(timeline: list[tuple[float, float, float]]) -> list[dict]:
    """Erzeugt deterministische Fake-Phrasen. Die «echten» Sprecher hängen von der absoluten Zeit ab;
    die zurückgegebenen IDs sind – wie bei echter Diarisierung – nur innerhalb eines Aufrufs gültig."""
    out = []
    step = 6.0
    local_ids: dict[int, int] = {}
    for rel0, rel1, abs0 in timeline:
        duration = rel1 - rel0
        t = (-(abs0 % step)) % step  # an absolutem 6-s-Raster ausrichten
        while t + 4.0 <= duration:
            idx = int((abs0 + t + 0.01) // step)
            true_speaker = (idx // 3) % 3
            local = local_ids.setdefault(true_speaker, len(local_ids))
            out.append({
                "start": rel0 + t,
                "end": rel0 + t + 4.5,
                "speaker": local,
                "text": _MOCK_SENTENCES[idx % len(_MOCK_SENTENCES)],
            })
            t += step
    out.sort(key=lambda x: x["start"])
    return out
