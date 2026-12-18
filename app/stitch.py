"""Zusammenfügen von Transkriptionsfenstern und Verknüpfung der Sprecher über Fenster hinweg.

Die Diarisierung liefert pro API-Aufruf lokale Sprecher-IDs (0, 1, 2 ...). Damit Sprecher
über mehrere Fenster stabil bleiben, überlappen sich die Fenster. Im Überlappungsbereich
werden lokale IDs anhand der zeitlichen Überschneidung den bereits bekannten globalen
Sprechern (S1, S2 ...) zugeordnet.
"""
from __future__ import annotations

import uuid
from collections import defaultdict

MIN_LINK_OVERLAP_S = 0.8


def _intersect(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def new_segment_id() -> str:
    return uuid.uuid4().hex[:10]


class Stitcher:
    def __init__(self, segments: list[dict] | None = None, committed_until: float = 0.0, next_speaker: int = 1):
        self.segments: list[dict] = segments if segments is not None else []
        self.committed_until = committed_until
        self.next_speaker = next_speaker

    def _new_key(self) -> str:
        key = f"S{self.next_speaker}"
        self.next_speaker += 1
        return key

    def choose_anchors(self, before: float, max_speakers: int = 8, clip_s: float = 6.0,
                       min_s: float = 2.0) -> list[tuple[str, float, float]]:
        """Wählt pro bekanntem Sprecher einen kurzen Referenzclip (absolute Zeiten) vor `before`.

        Bevorzugt werden möglichst aktuelle Segmente mit ausreichender Länge."""
        best: dict[str, dict] = {}
        last_seen: dict[str, float] = {}
        for seg in self.segments:
            if seg["end"] > before:
                continue
            last_seen[seg["speaker"]] = max(last_seen.get(seg["speaker"], 0), seg["end"])
            if seg["end"] - seg["start"] >= min_s:
                best[seg["speaker"]] = seg  # Segmente sind chronologisch – das letzte gewinnt
        keys = sorted(best, key=lambda k: -last_seen[k])[:max_speakers]
        return [(k, best[k]["start"], min(best[k]["end"], best[k]["start"] + clip_s)) for k in keys]

    def link_speakers(self, phrases: list[dict], region_start: float, region_end: float,
                      anchor_votes: dict[tuple[int, str], float] | None = None) -> dict[int, str]:
        """phrases: absolute Zeiten mit lokaler Sprecher-ID. Gibt Mapping lokal -> global zurück."""
        overlap: dict[tuple[int, str], float] = defaultdict(float)
        for k, v in (anchor_votes or {}).items():
            overlap[k] += v
        if region_end > region_start:
            committed = [s for s in self.segments if s["end"] > region_start and s["start"] < region_end]
            for p in phrases:
                p0, p1 = max(p["start"], region_start), min(p["end"], region_end)
                if p1 <= p0:
                    continue
                for s in committed:
                    ov = _intersect(p0, p1, s["start"], s["end"])
                    if ov > 0:
                        overlap[(p["speaker"], s["speaker"])] += ov

        mapping: dict[int, str] = {}
        used: set[str] = set()
        for (local, glob), ov in sorted(overlap.items(), key=lambda kv: -kv[1]):
            if ov < MIN_LINK_OVERLAP_S or local in mapping or glob in used:
                continue
            mapping[local] = glob
            used.add(glob)
        for p in phrases:
            if p["speaker"] not in mapping:
                mapping[p["speaker"]] = self._new_key()
        return mapping

    def add_window(self, window_start: float, window_end: float, phrases_rel: list[dict],
                   final: bool = False, guard_s: float = 2.0,
                   anchors: list[tuple[str, float, float]] | None = None, prefix_s: float = 0.0) -> list[dict]:
        """Fügt das Ergebnis eines Fensters hinzu. Gibt die neu übernommenen Segmente zurück.

        anchors: [(globaler Sprecher, rel_start, rel_end)] – Referenzclips am Anfang der Anfrage.
        prefix_s: relative Position, an der das eigentliche Fenster in der Anfrage beginnt.
        """
        anchor_votes: dict[tuple[int, str], float] = defaultdict(float)
        phrases = []
        for p in phrases_rel:
            mid = (p["start"] + p["end"]) / 2
            if mid < prefix_s:
                for key, r0, r1 in anchors or []:
                    ov = _intersect(p["start"], p["end"], r0, r1)
                    if ov > 0:
                        anchor_votes[(p["speaker"], key)] += ov
                continue
            shift = window_start - prefix_s
            phrases.append({**p, "start": max(window_start, p["start"] + shift), "end": p["end"] + shift})

        mapping = self.link_speakers(phrases, window_start, self.committed_until, anchor_votes)
        limit = window_end if final else max(self.committed_until, window_end - guard_s)

        added = []
        last_end = self.committed_until
        for p in phrases:
            mid = (p["start"] + p["end"]) / 2
            if mid < self.committed_until:
                continue
            if not final and mid >= limit:
                continue
            seg = {
                "id": new_segment_id(),
                "start": round(p["start"], 2),
                "end": round(p["end"], 2),
                "speaker": mapping[p["speaker"]],
                "text": p["text"],
            }
            self.segments.append(seg)
            added.append(seg)
            last_end = max(last_end, p["end"])
        self.committed_until = window_end if final else max(limit, last_end)
        return added


def map_speakers_by_overlap(new_segments: list[dict], reference_segments: list[dict],
                            reference_names: dict[str, str], min_share: float = 0.3) -> dict[str, str]:
    """Ordnet Sprecherschlüssel der finalen Transkription den Namen aus der Live-Transkription zu."""
    total: dict[str, float] = defaultdict(float)
    by_name: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    refs = [r for r in reference_segments if reference_names.get(r["speaker"])]
    refs.sort(key=lambda r: r["start"])
    for s in new_segments:
        total[s["speaker"]] += s["end"] - s["start"]
        for r in refs:
            if r["start"] >= s["end"]:
                break
            ov = _intersect(s["start"], s["end"], r["start"], r["end"])
            if ov > 0:
                by_name[s["speaker"]][reference_names[r["speaker"]]] += ov
    result = {}
    for key, names in by_name.items():
        name, ov = max(names.items(), key=lambda kv: kv[1])
        if total[key] > 0 and ov / total[key] >= min_share:
            result[key] = name
    return result


def merge_speakers_with_same_name(speakers: dict[str, dict], segments: list[dict]) -> None:
    """Fasst Sprecherschlüssel mit identischem Namen zusammen (in place)."""
    first_by_name: dict[str, str] = {}
    remap: dict[str, str] = {}
    for key in sorted(speakers, key=lambda k: (len(k), k)):
        name = (speakers[key].get("name") or "").strip()
        if not name:
            continue
        low = name.lower()
        if low in first_by_name:
            remap[key] = first_by_name[low]
        else:
            first_by_name[low] = key
    for seg in segments:
        if seg["speaker"] in remap:
            seg["speaker"] = remap[seg["speaker"]]
    for key in remap:
        speakers.pop(key, None)
