# Scribe – Besprechungen transkribieren mit Sprechererkennung

Web-App (PWA) zum Aufnehmen oder Hochladen von Besprechungen. Die Transkription läuft über
**MAI-Transcribe-2.5** (Azure Speech, Fast-Transcription-API) inklusive Sprecher-Diarisierung.
Das Ergebnis wird im Browser bearbeitet und als **Word-Dokument** heruntergeladen.

Läuft in jedem modernen Browser auf PC, Mac und Android (auch iPhone). Die App lässt sich über
«Zum Startbildschirm hinzufügen» bzw. «App installieren» wie eine native App verwenden.

## Funktionen

| Funktion | Umsetzung |
|---|---|
| Aufnahme im Browser | MediaRecorder; Audio wird alle 5 s auf den Server übertragen (kein Datenverlust bei Abbruch), Bildschirm bleibt wach |
| Datei-Upload | MP3, M4A, WAV, OGG, FLAC, WebM, MP4 … bis 500 MB (Konvertierung per ffmpeg) |
| Live-Transkript | Etwa alle 30 s wird der neue Abschnitt mit MAI-Transcribe transkribiert |
| **Sprecher benennen, sobald jemand das erste Mal spricht** | Erscheint eine neue Stimme, öffnet sich ein Popup mit dem ersten Satz und den Teilnehmenden zur Auswahl |
| Sprecher über die ganze Sitzung stabil | «Stimm-Anker»: Jedem Abschnitt werden kurze Referenzclips der bekannten Sprecher vorangestellt, damit die Diarisierung sie wiedererkennt |
| Finale Transkription | Nach dem Beenden wird die gesamte Aufnahme nochmals in grossen Blöcken (20 min) transkribiert; die Namen aus der Live-Phase werden automatisch übertragen |
| Teilnehmende aus Kalender | a) `.ics`-Einladung importieren (Drag & Drop) oder b) **Scribe-Postfach zur Besprechung einladen**: Die App liest dessen Kalender (Microsoft Graph) |
| Agenda als Kontext | Aus der Einladung, einem Anhang (.docx/.pdf/.txt) oder manuell. Namen und Fachbegriffe gehen als Keyword-Biasing an das Modell; Agendapunkte gliedern das Transkript |
| Bearbeiten | Text korrigieren, Sprecher pro Segment ändern, Sprecher umbenennen/zusammenführen, Segmente teilen/zusammenführen/löschen, Suchen & Ersetzen, Audio pro Segment abspielen |
| Export | Word (.docx) mit Teilnehmenden, Agenda und nach Agendapunkten gegliedertem Transkript |

## Architektur

```
Browser (PWA) ──HTTPS──► Azure Container App (FastAPI + ffmpeg, 1 Instanz)
                              │  ├─ /data  → Azure Files (Audio, Transkripte)
                              │  ├─ Azure Speech / MAI-Transcribe-2.5 (Managed Identity)
                              │  └─ Microsoft Graph (optional, Kalender des Scribe-Postfachs)
```

- `app/main.py` – REST-API und Auslieferung des Frontends
- `app/processing.py` – Live- und finale Transkription (Hintergrundjobs)
- `app/stitch.py` – Zusammenfügen der Abschnitte und Sprecherverknüpfung
- `app/transcriber.py` – MAI-Transcribe-Client (`enhancedMode.model = MAI-Transcribe-2.5`, Diarisierung, Phrase-Liste)
- `app/agenda.py`, `app/calendar_graph.py` – Import von Einladungen und Agenda
- `app/export_docx.py` – Word-Export
- `app/static/` – Frontend (Vanilla JS, kein Build-Schritt)

## Lokal starten (Demo-Modus ohne Azure)

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt       # ffmpeg muss installiert sein
uvicorn app.main:app --reload
# http://localhost:8000
```

Ohne `AZURE_SPEECH_ENDPOINT` läuft die App im **Demo-Modus** mit Beispieltext. So lässt sich die Oberfläche testen.
Mit echtem Modell:

```bash
export AZURE_SPEECH_ENDPOINT=https://<ressource>.cognitiveservices.azure.com
export AZURE_SPEECH_KEY=<key>         # oder weglassen und `az login` (Entra ID) verwenden
uvicorn app.main:app
```

Tests: `pip install pytest && pytest`

> Hinweis: Mikrofonzugriff im Browser funktioniert nur über HTTPS oder `localhost`.

## Deployment auf Azure

```bash
az login
RG=rg-scribe LOCATION=westeurope ./infra/deploy.sh
```

Das Skript erstellt Container Registry, baut das Image (`az acr build`) und deployt `infra/main.bicep`:
Container App (genau 1 Instanz), Azure Files, Azure-Speech-Ressource (AIServices, lokale Schlüssel deaktiviert),
Managed Identity mit den Rollen *AcrPull* und *Cognitive Services User*.

MAI-Transcribe ist u.a. in `westeurope`, `northeurope` und `swedencentral` verfügbar, aber **nicht in der Schweiz**.
Das Audio wird also in der gewählten EU-Region verarbeitet.

### Anmeldung (wichtig)

Die App hat keine eigene Benutzerverwaltung. Schütze sie mit der integrierten Entra-ID-Anmeldung von Container Apps:

```bash
az ad app create --display-name scribe --web-redirect-uris https://<app-fqdn>/.auth/login/aad/callback --enable-id-token-issuance
az containerapp auth microsoft update -g rg-scribe -n scribe-app \
  --client-id <appId> --client-secret <secret> --tenant-id <tenantId> --yes
az containerapp auth update -g rg-scribe -n scribe-app --unauthenticated-client-action RedirectToLoginPage --enabled true
```

Optional lässt sich der Zugriff über «Zuweisung erforderlich» in der Enterprise-App auf eine Gruppe beschränken.
Alle angemeldeten Personen sehen alle Sitzungen. Für eine Trennung pro Person oder Team müsste die
Sitzungsliste nach dem Header `X-MS-CLIENT-PRINCIPAL-NAME` gefiltert werden (siehe nächste Schritte).

### Kalenderanbindung (optional)

1. Ein Postfach anlegen, z.B. `scribe@firma.ch`. Dieses Postfach zu Besprechungen einladen, die transkribiert werden sollen.
2. Eine Entra-App-Registrierung mit der **Anwendungsberechtigung** `Calendars.Read` (Microsoft Graph) erstellen und Admin-Zustimmung erteilen.
3. **Zugriff auf das Scribe-Postfach beschränken** (sonst kann die App alle Kalender lesen), z.B. per
   [RBAC for Applications in Exchange Online](https://learn.microsoft.com/exchange/permissions-exo/application-rbac)
   oder einer Application Access Policy.
4. Beim Deployment setzen:
   `SCRIBE_MAILBOX=scribe@firma.ch GRAPH_TENANT_ID=… GRAPH_CLIENT_ID=… GRAPH_CLIENT_SECRET=… ./infra/deploy.sh`

Danach erscheint bei «Neue Besprechung» der Knopf **«Aus Kalender übernehmen»**. Er übernimmt Titel, Teilnehmende,
den Einladungstext (ohne Teams-Einwahlblock) sowie Agenda-Anhänge (.docx/.pdf/.txt). Ohne diese Anbindung
funktioniert der Import einer `.ics`-Datei, z.B. aus Outlook «Speichern unter».

## Konfiguration (Umgebungsvariablen)

| Variable | Standard | Bedeutung |
|---|---|---|
| `AZURE_SPEECH_ENDPOINT` | – | Endpunkt der Speech-/Foundry-Ressource. Ohne Angabe: Demo-Modus |
| `AZURE_SPEECH_KEY` | – | Optional; sonst Managed Identity / Entra ID |
| `TRANSCRIBE_MODEL` | `MAI-Transcribe-2.5` | oder `MAI-Transcribe-2` |
| `TRANSCRIBE_STYLE` | `clean` | `clean` (ohne Füllwörter) oder `verbatim` |
| `TRANSCRIBE_LOCALE` | leer | Sprache erzwingen (z.B. `de`); leer = automatisch |
| `LIVE_STEP_SECONDS` | 30 | Intervall der Live-Transkription |
| `LIVE_OVERLAP_SECONDS` | 10 | Überlappung der Live-Abschnitte |
| `ANCHOR_MAX_SPEAKERS` / `ANCHOR_CLIP_SECONDS` | 8 / 6 | Stimm-Anker pro Anfrage |
| `FINAL_PASS` | true | Nach der Aufnahme komplett neu transkribieren |
| `FINAL_CHUNK_SECONDS` | 1200 | Blockgrösse der finalen Transkription (Diarisierung ist auf ca. 30 min begrenzt) |
| `DATA_DIR` | `./data` | Ablage für Audio und Transkripte |

## Kosten und Kontingent

Abgerechnet wird pro Audiominute. Live-Abschnitte (30 s neues Audio + 10 s Überlappung + Anker) und die finale
Transkription zusammen ergeben grob das **2,5- bis 3-Fache** der Aufnahmedauer. Wer Kosten sparen will, setzt
`FINAL_PASS=false` (dann gilt das Live-Transkript) oder erhöht `LIVE_STEP_SECONDS`.
Das Standardkontingent beträgt 100 Audiostunden pro Tag und Ressource.

## Datenschutz

- Besprechungsinhalte sind in der Regel vertraulich. Vor dem Einsatz prüfen, ob die Verarbeitung gemäss der
  internen Weisung zur Nutzung von generativer KI zulässig ist (Azure-Region, Einwilligung der Teilnehmenden).
- Audio und Transkripte liegen nur im eigenen Azure-Storage. Über das Papierkorb-Symbol werden sie vollständig gelöscht.
- Der Service Worker cached keine Inhalte auf den Geräten.

## Bekannte Grenzen und nächste Schritte

- Die Sprecherzuordnung beruht auf der Diarisierung des Modells, nicht auf hinterlegten Stimmprofilen. Bei sehr
  ähnlichen Stimmen kann eine Korrektur im Editor nötig sein.
- Wird eine Aufnahme durch Neuladen der Seite unterbrochen, lässt sie sich abschliessen, aber nicht fortsetzen.
- Mögliche Erweiterungen: automatisches Protokoll mit Beschlüssen und Pendenzen (z.B. Azure OpenAI),
  Sitzungen pro Person oder Team, Teams-Bot für Online-Meetings.
