"""Konfiguration über Umgebungsvariablen."""
import os
from pathlib import Path


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


class Settings:
    # Azure Speech / Foundry-Ressource, z.B. https://mein-speech.cognitiveservices.azure.com
    speech_endpoint: str = os.environ.get("AZURE_SPEECH_ENDPOINT", "").rstrip("/")
    # Optional: Schlüssel. Ohne Schlüssel wird Managed Identity / Entra ID verwendet.
    speech_key: str = os.environ.get("AZURE_SPEECH_KEY", "")
    api_version: str = os.environ.get("AZURE_SPEECH_API_VERSION", "2025-10-15")
    model: str = os.environ.get("TRANSCRIBE_MODEL", "MAI-Transcribe-2.5")
    # "clean" (ohne Füllwörter) oder "verbatim"
    style: str = os.environ.get("TRANSCRIBE_STYLE", "clean")
    # Standardsprache, leer = automatische Erkennung
    default_locale: str = os.environ.get("TRANSCRIBE_LOCALE", "")
    # Mock-Modus für lokale Entwicklung (ohne Azure)
    mock: bool = os.environ.get("TRANSCRIBE_MOCK", "").lower() in ("1", "true", "yes") or not speech_endpoint

    data_dir: Path = Path(os.environ.get("DATA_DIR", "./data")).resolve()

    # Live-Transkription während der Aufnahme
    live_step_s: float = _float("LIVE_STEP_SECONDS", 30)      # neue Audiodauer pro Live-Durchlauf
    live_overlap_s: float = _float("LIVE_OVERLAP_SECONDS", 10)  # Überlappung zwischen Fenstern
    # Stimm-Anker: kurze Referenzclips bekannter Sprecher, die jedem Fenster vorangestellt werden
    anchor_speakers: int = int(_float("ANCHOR_MAX_SPEAKERS", 8))
    anchor_clip_s: float = _float("ANCHOR_CLIP_SECONDS", 6)
    # Finale Transkription (hochwertig, ganze Aufnahme in grossen Blöcken)
    final_chunk_s: float = _float("FINAL_CHUNK_SECONDS", 20 * 60)  # Diarisierung ist auf ~30 min limitiert
    final_overlap_s: float = _float("FINAL_OVERLAP_SECONDS", 60)
    final_pass: bool = os.environ.get("FINAL_PASS", "true").lower() not in ("0", "false", "no")

    # Kalender (Microsoft Graph) – optional
    graph_tenant_id: str = os.environ.get("GRAPH_TENANT_ID", "")
    graph_client_id: str = os.environ.get("GRAPH_CLIENT_ID", "")
    graph_client_secret: str = os.environ.get("GRAPH_CLIENT_SECRET", "")
    # Postfach, das zu Besprechungen eingeladen wird, z.B. scribe@firma.ch
    scribe_mailbox: str = os.environ.get("SCRIBE_MAILBOX", "")

    @property
    def calendar_enabled(self) -> bool:
        return bool(self.scribe_mailbox and (self.graph_client_secret or os.environ.get("GRAPH_USE_MANAGED_IDENTITY")))


settings = Settings()
settings.data_dir.mkdir(parents=True, exist_ok=True)
