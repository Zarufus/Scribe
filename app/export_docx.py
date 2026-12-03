"""Export des bearbeiteten Transkripts als Word-Dokument."""
import io
from datetime import datetime

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Pt, RGBColor

from .agenda import agenda_items


def fmt_time(seconds: float) -> str:
    s = int(seconds or 0)
    return f"{s // 3600:02d}:{(s % 3600) // 60:02d}:{s % 60:02d}"


def speaker_label(s: dict, key: str) -> str:
    name = ((s.get("speakers") or {}).get(key) or {}).get("name")
    return name or f"Sprecher {key.lstrip('S')}"


def sections(s: dict) -> list[tuple[str | None, list[dict]]]:
    """Teilt die Segmente anhand der Agenda-Markierungen in Abschnitte auf."""
    items = agenda_items(s.get("agenda_text", ""))
    markers = sorted(
        (m for m in s.get("agenda_markers") or [] if 0 <= m.get("index", -1) < len(items)),
        key=lambda m: m["t"],
    )
    segs = sorted(s.get("segments") or [], key=lambda x: x["start"])
    if not markers:
        return [(None, segs)]
    out: list[tuple[str | None, list[dict]]] = []
    first = [x for x in segs if x["start"] < markers[0]["t"]]
    if first:
        out.append((None, first))
    for i, m in enumerate(markers):
        end = markers[i + 1]["t"] if i + 1 < len(markers) else float("inf")
        out.append((items[m["index"]], [x for x in segs if m["t"] <= x["start"] < end]))
    return out


def build_docx(s: dict) -> bytes:
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)

    doc.add_heading(s.get("title") or "Transkript", level=0)

    created = datetime.fromtimestamp(s.get("created") or 0)
    meta = doc.add_table(rows=0, cols=2)
    meta.style = "Light List"
    rows = [("Datum", created.strftime("%d.%m.%Y %H:%M")), ("Dauer", fmt_time(s.get("duration") or 0))]
    names = [p.get("name") for p in s.get("participants") or [] if p.get("name")]
    if names:
        rows.append(("Teilnehmende", ", ".join(names)))
    for k, v in rows:
        cells = meta.add_row().cells
        cells[0].text, cells[1].text = k, v

    items = agenda_items(s.get("agenda_text", ""))
    if items:
        doc.add_heading("Agenda", level=1)
        for it in items:
            doc.add_paragraph(it, style="List Number")

    doc.add_heading("Transkript", level=1)
    for title, segs in sections(s):
        if title:
            doc.add_heading(title, level=2)
        prev_speaker, para = None, None
        for seg in segs:
            text = (seg.get("text") or "").strip()
            if not text:
                continue
            if seg["speaker"] == prev_speaker and para is not None:
                para.add_run(" " + text)
                continue
            para = doc.add_paragraph()
            para.paragraph_format.space_before = Pt(6)
            r = para.add_run(speaker_label(s, seg["speaker"]))
            r.bold = True
            t = para.add_run(f"  [{fmt_time(seg['start'])}]")
            t.font.size = Pt(8)
            t.font.color.rgb = RGBColor(0x80, 0x80, 0x80)
            para.add_run("\n" + text)
            prev_speaker = seg["speaker"]

    foot = doc.sections[0].footer.paragraphs[0]
    foot.text = f"Erstellt mit Scribe · {datetime.now().strftime('%d.%m.%Y')}"
    foot.alignment = WD_ALIGN_PARAGRAPH.RIGHT

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
