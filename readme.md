# 🌌 SkyWander

Controlador para **montagem equatorial alemã** com motores de passo, rodando num Raspberry Pi.
Um único serviço controla a montagem e atende vários programas ao mesmo tempo:

| Conexão | Porta | Clientes |
|---------|-------|----------|
| Stellarium (protocolo binário) | TCP 10000 | Stellarium → *Telescope Control* → "External software or a remote computer" |
| LX200 (com extensões OnStepX) | TCP 9999 | Stellarium (LX200), SkySafari, INDI *LX200 Basic* |
| INDI | TCP 7624 | KStars/Ekos (direto, ou `indiserver "SkyWander Mount"@pi:7624 ...`) |
| ASCOM Alpaca | HTTP 11111, descoberta UDP 32227 | NINA, SharpCap, qualquer cliente Alpaca |
| Gamepad | USB/Bluetooth (evdev) | movimento manual, abort, home, tracking |
| Botões e LED | GPIO | park e desligar, ir para home, status |

O comportamento de montagem segue o **OnStepX**: convenção de eixos, escolha do lado do pilar,
meridian flip com waypoint, limites, park persistente e posição home sem chaves de fim de curso.

## Arquitetura

```
adapters (stellarium, lx200, indi, alpaca, gamepad, button, led)   ← plugins de entrada
        │ chamam
application.MountService   (único dono da montagem; tick a 10 Hz)
   goto · tracking · park · limites · pulse guide
        │ usa
domain (geometria, limites, lado do pilar)   astro (ERFA)   motion (planejador, eixos)
                                                                └ drivers: gpio (lgpio) · simulated
```

Detalhes e decisões: `docs/superpowers/specs/2026-12-02-overhaul-design.md`.

## Instalação no Raspberry Pi

```bash
git clone <repo> && cd SkyWander.Api
sudo bash deploy.sh                 # instala serviço systemd, cria /etc/skywander/config.toml
sudo nano /etc/skywander/config.toml
sudo systemctl restart skywander
```

Depois siga `docs/commissioning.md` (sentido dos eixos, home, primeira noite).

## Desenvolvimento (sem hardware)

```bash
python -m venv .venv && .venv/bin/pip install -e ".[dev]"
python -m skywander run --config config.simulator.toml   # motores simulados
pytest && ruff check src tests && mypy
```

## Estendendo

Novas conexões e drivers de motor são plugins. Um pacote externo registra uma fábrica num
*entry point*:

```toml
[project.entry-points."skywander.frontends"]
meu_protocolo = "meu_pacote:create"      # create(settings) -> Frontend

[project.entry-points."skywander.drivers"]
pico = "meu_pacote.pico:create"          # create(options, axis_config, clock) -> AxisDriver
```

e é habilitado no config com `[frontends.meu_protocolo]` ou `driver = "pico"`. Um `Frontend` tem
`name`, `async start(mount)` e `async stop()`, e só fala com a montagem pelos métodos do
`MountService`.
