#!/usr/bin/env bash
# Instala o SkyWander como serviço systemd no Raspberry Pi.
# Uso: sudo bash deploy.sh
set -euo pipefail

SERVICE_NAME="${SERVICE_NAME:-skywander}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="${APP_DIR:-$SCRIPT_DIR}"
CONFIG_DIR="/etc/skywander"
STATE_DIR="/var/lib/skywander"

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Execute com sudo: sudo bash deploy.sh"
  exit 1
fi

APP_USER="${APP_USER:-${SUDO_USER:-pi}}"
if ! id -u "$APP_USER" >/dev/null 2>&1; then
  echo "Erro: usuario APP_USER=$APP_USER nao existe."
  exit 1
fi

echo "==> Dependencias do sistema"
apt-get update
apt-get install -y python3-venv python3-dev build-essential swig liblgpio-dev

echo "==> Grupos de acesso ao hardware (gpio, input para o gamepad)"
for group in gpio input; do
  getent group "$group" >/dev/null && usermod -aG "$group" "$APP_USER"
done

echo "==> Virtualenv e pacote"
if [[ ! -d "$APP_DIR/.venv" ]]; then
  sudo -u "$APP_USER" python3 -m venv "$APP_DIR/.venv"
fi
sudo -u "$APP_USER" "$APP_DIR/.venv/bin/python" -m pip install --upgrade pip
sudo -u "$APP_USER" "$APP_DIR/.venv/bin/pip" install "$APP_DIR[pi,gamepad]"

echo "==> Configuracao e estado"
install -d -m 755 "$CONFIG_DIR"
if [[ ! -f "$CONFIG_DIR/config.toml" ]]; then
  install -m 644 "$APP_DIR/config.example.toml" "$CONFIG_DIR/config.toml"
  echo "Criado $CONFIG_DIR/config.toml a partir do exemplo: revise pinos e site."
fi
install -d -m 755 -o "$APP_USER" -g "$APP_USER" "$STATE_DIR"

echo "==> Permissao para desligar pelo botao de park (systemctl poweroff)"
cat > "/etc/polkit-1/rules.d/50-skywander-poweroff.rules" <<EOF
polkit.addRule(function(action, subject) {
  if (action.id == "org.freedesktop.login1.power-off" && subject.user == "${APP_USER}") {
    return polkit.Result.YES;
  }
});
EOF

SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"
echo "==> Servico systemd em $SERVICE_FILE"
cat > "$SERVICE_FILE" <<EOF
[Unit]
Description=SkyWander mount controller
After=network-online.target time-sync.target
Wants=network-online.target

[Service]
User=${APP_USER}
WorkingDirectory=${APP_DIR}
Environment=PYTHONUNBUFFERED=1
ExecStart=${APP_DIR}/.venv/bin/python -m skywander run --config ${CONFIG_DIR}/config.toml
# prioridade de tempo real para a thread que gera os passos
AmbientCapabilities=CAP_SYS_NICE
LimitRTPRIO=99
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable "${SERVICE_NAME}"
systemctl restart "${SERVICE_NAME}"

echo "==> Deploy concluido"
systemctl --no-pager --full status "${SERVICE_NAME}" || true
