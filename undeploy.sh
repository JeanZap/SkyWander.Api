#!/usr/bin/env bash
# Remove o serviço do SkyWander. Configuração e estado ficam, a menos que use --purge.
# Uso: sudo bash undeploy.sh [--purge]
set -euo pipefail

SERVICE_NAME="${SERVICE_NAME:-skywander}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="${APP_DIR:-$SCRIPT_DIR}"
PURGE=false
[[ "${1:-}" == "--purge" ]] && PURGE=true

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Execute com sudo: sudo bash undeploy.sh [--purge]"
  exit 1
fi

SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"

echo "==> Parando e desabilitando ${SERVICE_NAME}"
if systemctl list-unit-files | grep -q "^${SERVICE_NAME}\.service"; then
  systemctl disable --now "${SERVICE_NAME}" || true
fi
rm -f "$SERVICE_FILE" "/etc/polkit-1/rules.d/50-skywander-poweroff.rules"
systemctl daemon-reload

if [[ "$PURGE" == "true" ]]; then
  echo "==> Removendo venv, configuracao e estado"
  rm -rf "$APP_DIR/.venv" /etc/skywander /var/lib/skywander
else
  echo "Configuracao (/etc/skywander) e estado (/var/lib/skywander) mantidos. Use --purge para remover."
fi

echo "==> Undeploy concluido"
