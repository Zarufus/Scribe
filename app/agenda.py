"""Import von Agenda, Teilnehmenden und Kontext aus Dateien (.txt, .md, .docx, .pdf, .ics)."""
import io
import re

_BULLET = re.compile(r"^\s*(?:[-*•–·▪]|\(?\d+(?:\.\d+)*[.)]?|[a-zA-Z][.)]|TOP\s*\d+\s*[:.)-]?|Traktandum\s*\d+\s*[:.)-]?)\s+", re.I)
_TEAMS_CUT = re.compile(r"^(_{8,}|-{8,}|Microsoft Teams|Join the meeting|An der Besprechung teilnehmen|Besprechungs-ID|Meeting ID)", re.I)


def clean_invite_body(text: str) -> str:
    """Entfernt Teams/Zoom-Einwahlblöcke aus einem Einladungstext."""
    lines = []
    for line in text.replace("\r\n", "\n").split("\n"):
        if _TEAMS_CUT.match(line.strip()):
            break
        lines.append(line.rstrip())
    out = "\n".join(lines).strip()
    return re.sub(r"\n{3,}", "\n\n", out)


def agenda_items(text: str) -> list[str]:
    items = []
    for line in (text or "").split("\n"):
        line = line.strip()
        if not line:
            continue
        item = _BULLET.sub("", line).strip()
        if item:
            items.append(item[:200])
    return items[:60]


def extract_text(filename: str, data: bytes) -> str:
    name = filename.lower()
    if name.endswith(".docx"):
        from docx import Document
        doc = Document(io.BytesIO(data))
        parts = [p.text for p in doc.paragraphs]
        for table in doc.tables:
            for row in table.rows:
                cells = [c.text.strip() for c in row.cells if c.text.strip()]
                if cells:
                    parts.append(" – ".join(dict.fromkeys(cells)))
        return "\n".join(parts).strip()
    if name.endswith(".pdf"):
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        return "\n".join((page.extract_text() or "") for page in reader.pages).strip()
    if name.endswith(".ics"):
        return parse_ics(data).get("agenda_text", "")
    for enc in ("utf-8", "cp1252", "latin-1"):
        try:
            return data.decode(enc).strip()
        except UnicodeDecodeError:
            continue
    return ""


def _mailto(value) -> str:
    v = str(value)
    return v[7:] if v.lower().startswith("mailto:") else v


def parse_ics(data: bytes) -> dict:
    from icalendar import Calendar
    cal = Calendar.from_ical(data)
    for ev in cal.walk("VEVENT"):
        participants = []
        seen = set()
        attendees = ev.get("ATTENDEE") or []
        if not isinstance(attendees, list):
            attendees = [attendees]
        organizer = ev.get("ORGANIZER")
        for a in ([organizer] if organizer else []) + attendees:
            email = _mailto(a).strip()
            name = str(a.params.get("CN", "")).strip().strip('"') if hasattr(a, "params") else ""
            key = (email or name).lower()
            if not key or key in seen:
                continue
            seen.add(key)
            participants.append({"name": name or email.split("@")[0], "email": email})
        start = ev.get("DTSTART")
        return {
            "title": str(ev.get("SUMMARY", "")).strip(),
            "start": start.dt.isoformat() if start else None,
            "participants": participants,
            "agenda_text": clean_invite_body(str(ev.get("DESCRIPTION", ""))),
        }
    raise ValueError("Keine Termin-Daten (VEVENT) in der Datei gefunden")


_WORD = re.compile(r"[A-Za-zÀ-ÿ0-9][\wÀ-ÿ&./-]*[\wÀ-ÿ]")
_STOP = set("""aber alle allem allen aller alles also auch auf aus bei beim bin bis bitte dann das dass dem den
der des die dies diese diesem diesen dieser dieses doch dort durch eine einem einen einer eines etwa euch für
gegen haben hat hier ihre ihren ihrer immer infos jede jedem jeden jeder jedes kann kein keine können mehr mit
nach neue neuen noch nur oder ohne sehr sein sich sind soll sowie über und uns unter vom von vor wann war was
weitere wenn werden wird wie wir zum zur zwischen the and for with from this that agenda item items punkt
punkte traktandum traktanden varia diverses""".split())


def keyword_phrases(participants: list[dict], agenda_text: str, vocabulary: str) -> list[str]:
    """Erzeugt die Begriffsliste (Keyword-Biasing) für MAI-Transcribe."""
    phrases: list[str] = []
    for line in (vocabulary or "").replace(",", "\n").replace(";", "\n").split("\n"):
        if line.strip():
            phrases.append(line.strip())
    for p in participants or []:
        name = (p.get("name") or "").strip()
        if name and "@" not in name:
            phrases.append(name)
            phrases.extend(part for part in name.split() if len(part) > 2)
    for item in agenda_items(agenda_text):
        if len(item.split()) <= 5:
            phrases.append(item)
        for w in _WORD.findall(item):
            if len(w) >= 5 and w.lower() not in _STOP and (w[0].isupper() or any(c.isdigit() for c in w)):
                phrases.append(w)
    seen, out = set(), []
    for p in phrases:
        if p.lower() not in seen:
            seen.add(p.lower())
            out.append(p)
    return out
