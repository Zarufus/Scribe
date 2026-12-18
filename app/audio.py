"""Audio-Hilfsfunktionen auf Basis von ffmpeg."""
import asyncio
import io
import wave
from pathlib import Path

SAMPLE_RATE = 16000
BYTES_PER_SECOND = SAMPLE_RATE * 2  # 16 bit mono


async def _run(*args: str) -> None:
    proc = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE
    )
    _, err = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg fehlgeschlagen: {err.decode(errors='ignore')[-800:]}")


async def decode_to_wav(src: Path, dst: Path) -> float:
    """Dekodiert eine beliebige Audiodatei (auch eine noch wachsende Aufnahme) zu 16 kHz Mono-WAV.

    Gibt die Dauer in Sekunden zurück.
    """
    tmp = dst.with_suffix(".tmp.wav")
    await _run("ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-err_detect", "ignore_err",
               "-i", str(src), "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE), "-sample_fmt", "s16", str(tmp))
    tmp.replace(dst)
    return wav_duration(dst)


async def encode_playback(src: Path, dst: Path) -> None:
    """Erzeugt eine kompakte MP3-Datei zur Wiedergabe im Browser."""
    tmp = dst.with_name(dst.stem + ".tmp" + dst.suffix)
    await _run("ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
               "-vn", "-ac", "1", "-ar", "22050", "-b:a", "48k", str(tmp))
    tmp.replace(dst)


def wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / float(w.getframerate())


def wav_slice(path: Path, start_s: float, end_s: float) -> bytes:
    """Schneidet einen Abschnitt aus einer WAV-Datei und gibt ihn als WAV-Bytes zurück."""
    with wave.open(str(path), "rb") as w:
        rate = w.getframerate()
        total = w.getnframes()
        a = max(0, min(total, int(start_s * rate)))
        b = max(a, min(total, int(end_s * rate)))
        w.setpos(a)
        frames = w.readframes(b - a)
        params = w.getparams()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out:
        out.setparams(params)
        out.writeframes(frames)
    return buf.getvalue()


def wav_compose(path: Path, pieces: list[tuple[float, float]], gap_s: float = 0.8) -> tuple[bytes, list[tuple[float, float, float]]]:
    """Setzt mehrere Abschnitte (absolute Zeiten) mit kurzer Stille dazwischen zu einer WAV zusammen.

    Gibt die WAV-Bytes und eine Zeitachse [(rel_start, rel_end, abs_start)] zurück.
    """
    timeline = []
    with wave.open(str(path), "rb") as w:
        rate, width, total = w.getframerate(), w.getsampwidth(), w.getnframes()
        params = w.getparams()
        silence = b"\x00" * int(gap_s * rate) * width
        out_frames = []
        pos = 0.0
        for i, (a_s, b_s) in enumerate(pieces):
            a = max(0, min(total, int(a_s * rate)))
            b = max(a, min(total, int(b_s * rate)))
            w.setpos(a)
            frames = w.readframes(b - a)
            if i:
                out_frames.append(silence)
                pos += gap_s
            out_frames.append(frames)
            dur = (b - a) / rate
            timeline.append((pos, pos + dur, a / rate))
            pos += dur
    buf = io.BytesIO()
    with wave.open(buf, "wb") as out:
        out.setparams(params)
        out.writeframes(b"".join(out_frames))
    return buf.getvalue(), timeline
