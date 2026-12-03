"""Optional: Besprechungen aus dem Kalender eines Scribe-Postfachs (Microsoft Graph) lesen.

Ablauf: Man lädt z.B. scribe@firma.ch zur Besprechung ein. Die App liest den Kalender
dieses Postfachs und übernimmt Titel, Teilnehmende, Einladungstext und Agenda-Anhänge.
"""
import base64
from datetime import datetime, timedelta, timezone

import httpx

from .agenda import clean_invite_body, extract_text
from .config import settings

GRAPH = "https://graph.microsoft.com/v1.0"
_credential = None


async def _token() -> str:
    global _credential
    if _credential is None:
        if settings.graph_client_secret:
            from azure.identity.aio import ClientSecretCredential
            _credential = ClientSecretCredential(settings.graph_tenant_id, settings.graph_client_id,
                                                 settings.graph_client_secret)
        else:
            from azure.identity.aio import DefaultAzureCredential
            _credential = DefaultAzureCredential()
    tok = await _credential.get_token("https://graph.microsoft.com/.default")
    return tok.token


async def _get(path: str, params: dict | None = None) -> dict:
    headers = {"Authorization": f"Bearer {await _token()}", "Prefer": 'outlook.body-content-type="text"'}
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.get(f"{GRAPH}{path}", params=params, headers=headers)
        r.raise_for_status()
        return r.json()


def _participants(ev: dict) -> list[dict]:
    me = settings.scribe_mailbox.lower()
    out, seen = [], set()
    people = [ev.get("organizer") or {}] + (ev.get("attendees") or [])
    for a in people:
        em = (a.get("emailAddress") or {})
        email = (em.get("address") or "").strip()
        name = (em.get("name") or "").strip()
        if (a.get("type") == "resource") or email.lower() == me:
            continue
        key = (email or name).lower()
        if key and key not in seen:
            seen.add(key)
            out.append({"name": name or email.split("@")[0], "email": email})
    return out


async def list_events(days_back: int = 1, days_ahead: int = 14) -> list[dict]:
    now = datetime.now(timezone.utc)
    data = await _get(f"/users/{settings.scribe_mailbox}/calendarView", {
        "startDateTime": (now - timedelta(days=days_back)).isoformat(),
        "endDateTime": (now + timedelta(days=days_ahead)).isoformat(),
        "$select": "id,subject,start,end,organizer,attendees,hasAttachments",
        "$orderby": "start/dateTime",
        "$top": "50",
    })
    return [{
        "id": ev["id"],
        "title": ev.get("subject") or "(ohne Titel)",
        "start": (ev.get("start") or {}).get("dateTime"),
        "timezone": (ev.get("start") or {}).get("timeZone"),
        "participants": _participants(ev),
        "has_attachments": ev.get("hasAttachments", False),
    } for ev in data.get("value", [])]


async def get_event(event_id: str) -> dict:
    base = f"/users/{settings.scribe_mailbox}/events/{event_id}"
    ev = await _get(base, {"$select": "id,subject,start,organizer,attendees,body,hasAttachments"})
    agenda = clean_invite_body((ev.get("body") or {}).get("content") or "")
    if ev.get("hasAttachments"):
        att = await _get(f"{base}/attachments")
        for a in att.get("value", []):
            name = a.get("name") or ""
            if a.get("@odata.type") != "#microsoft.graph.fileAttachment" or not a.get("contentBytes"):
                continue
            if not name.lower().endswith((".docx", ".pdf", ".txt", ".md")):
                continue
            try:
                text = extract_text(name, base64.b64decode(a["contentBytes"]))
            except Exception:  # noqa: BLE001 - defekte Anhänge ignorieren
                continue
            if text:
                agenda = (agenda + f"\n\n[{name}]\n" + text).strip()
    return {
        "title": ev.get("subject") or "",
        "start": (ev.get("start") or {}).get("dateTime"),
        "participants": _participants(ev),
        "agenda_text": agenda,
        "calendar_event": ev.get("id"),
    }
