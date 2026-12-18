import asyncio
import wave

from app.processing import transcribe_window
from app.stitch import Stitcher, map_speakers_by_overlap, merge_speakers_with_same_name
from app.transcriber import _mock_transcribe, build_definition, parse_response


def true_speaker(t):
    return (int(t // 6) // 3) % 3


def silent_wav(path, seconds):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\x00" * int(seconds * 16000) * 2)
    return path


def run_windows(tmp_path, duration, step, overlap):
    wav = silent_wav(tmp_path / "a.wav", duration)
    st = Stitcher()
    end = 0.0

    async def go():
        nonlocal end
        while end < duration:
            end = min(st.committed_until + step, duration)
            start = max(0.0, st.committed_until - overlap)
            await transcribe_window(st, wav, start, end, end >= duration, [], None)

    asyncio.run(go())
    return st


def test_live_windows_keep_speakers_consistent(tmp_path):
    st = run_windows(tmp_path, 300, 30, 10)
    # keine Duplikate, chronologisch
    starts = [s["start"] for s in st.segments]
    assert starts == sorted(starts)
    assert len(starts) == len(set(starts))
    # jeder echte Sprecher wird genau einem globalen Schlüssel zugeordnet
    mapping = {}
    for s in st.segments:
        mapping.setdefault(true_speaker(s["start"]), set()).add(s["speaker"])
    assert all(len(v) == 1 for v in mapping.values()), mapping
    assert len({k for v in mapping.values() for k in v}) == 3


def test_large_chunks_keep_speakers_consistent(tmp_path):
    st = run_windows(tmp_path, 900, 200, 30)
    keys = {}
    for s in st.segments:
        keys.setdefault(true_speaker(s["start"]), set()).add(s["speaker"])
    assert all(len(v) == 1 for v in keys.values()), keys


def test_full_coverage(tmp_path):
    st = run_windows(tmp_path, 120, 30, 10)
    expected = len(_mock_transcribe([(0, 120, 0)]))
    assert len(st.segments) == expected


def test_map_and_merge():
    live = [{"start": 0, "end": 5, "speaker": "S1"}, {"start": 5, "end": 10, "speaker": "S2"}]
    final = [{"start": 0.2, "end": 4.8, "speaker": "S1"}, {"start": 5.1, "end": 9, "speaker": "S2"},
             {"start": 20, "end": 25, "speaker": "S3"}]
    names = map_speakers_by_overlap(final, live, {"S1": "Anna", "S2": "Beat"})
    assert names == {"S1": "Anna", "S2": "Beat"}
    speakers = {"S1": {"name": "Anna"}, "S2": {"name": "Beat"}, "S3": {"name": "anna"}}
    segs = [dict(x) for x in final]
    merge_speakers_with_same_name(speakers, segs)
    assert set(speakers) == {"S1", "S2"}
    assert segs[2]["speaker"] == "S1"


def test_definition_and_parse():
    d = build_definition(["Anna Muster"], "de")
    assert d["enhancedMode"]["enabled"] is True
    assert d["enhancedMode"]["model"].startswith("MAI-Transcribe")
    assert d["diarization"] == {"enabled": True}
    assert d["locales"] == ["de"]
    out = parse_response({"phrases": [{"offsetMilliseconds": 1000, "durationMilliseconds": 500, "speaker": 1, "text": "Hallo"}]})
    assert out == [{"start": 1.0, "end": 1.5, "speaker": 1, "text": "Hallo"}]
