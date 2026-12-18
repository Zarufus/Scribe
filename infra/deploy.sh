#!/usr/bin/env bash
# Scribe nach Azure Container Apps deployen.
# Voraussetzungen: Azure CLI (az), angemeldet mit `az login`, Rechte zum Erstellen von Ressourcen + Rollenzuweisungen.
#
#   RG=rg-scribe LOCATION=westeurope ./infra/deploy.sh
#
# Optional für die Kalenderanbindung:
#   SCRIBE_MAILBOX=scribe@firma.ch GRAPH_TENANT_ID=... GRAPH_CLIENT_ID=... GRAPH_CLIENT_SECRET=... ./infra/deploy.sh
set -euo pipefail

RG="${RG:-rg-scribe}"
LOCATION="${LOCATION:-westeurope}"
PREFIX="${PREFIX:-scribe}"
TAG="${TAG:-$(date +%Y%m%d%H%M%S)}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

az group create -n "$RG" -l "$LOCATION" -o none

ACR="${ACR:-${PREFIX}acr$(az group show -n "$RG" --query id -o tsv | sha1sum | cut -c1-8)}"
if ! az acr show -n "$ACR" -g "$RG" -o none 2>/dev/null; then
  echo "Erstelle Container Registry $ACR …"
  az acr create -n "$ACR" -g "$RG" -l "$LOCATION" --sku Basic -o none
fi

echo "Baue Image scribe:$TAG in $ACR …"
az acr build -r "$ACR" -t "scribe:$TAG" "$ROOT" -o none

echo "Deploye Infrastruktur …"
az deployment group create -g "$RG" -f "$ROOT/infra/main.bicep" -o table \
  --query "properties.outputs" \
  -p location="$LOCATION" prefix="$PREFIX" acrName="$ACR" image="scribe:$TAG" \
     transcribeLocale="${TRANSCRIBE_LOCALE:-}" \
     scribeMailbox="${SCRIBE_MAILBOX:-}" graphTenantId="${GRAPH_TENANT_ID:-}" \
     graphClientId="${GRAPH_CLIENT_ID:-}" graphClientSecret="${GRAPH_CLIENT_SECRET:-}"

echo
echo "Fertig. WICHTIG: Zugriff mit Entra ID schützen (siehe README, Abschnitt «Anmeldung»)."
