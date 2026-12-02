# SkyWander — Overhaul: design

Data: 2026-12-02 · Status: aprovado para execução

## 1. Intenção

O SkyWander controla uma montagem equatorial alemã (GEM) com dois motores de passo
(drivers A4988) num Raspberry Pi. Hoje a única entrada usada de verdade é
`telescope_control.py` (protocolo binário de telescópio do Stellarium); `main.py`
(Flask + Remote Control do Stellarium) foi descontinuado.

O overhaul reescreve o projeto do zero com arquitetura limpa para:

- aceitar **várias formas de conexão ao mesmo tempo**, sendo trivial adicionar novas;
- ser compatível com **INDI** (KStars/Ekos), **ASCOM Alpaca** (NINA, etc.),
  **LX200** (SkySafari, Stellarium, driver LX200 do INDI) e o protocolo atual do Stellarium;
- resolver os problemas de controle de montagem que o OnStepX já enfrentou
  (seção 4) em vez de redescobri-los;
- rodar e ser testável **fora do Pi** (simulador de hardware).

## 2. Objetivos, não-objetivos, anti-objetivos

**Objetivos**
- Uma única fonte de verdade sobre o estado da montagem; todos os canais falam com ela.
- Adaptadores de entrada (protocolos) e de saída (motores, persistência) plugáveis
  via configuração e *entry points* Python.
- Goto, sync, tracking (sideral/lunar/solar/King), park/unpark, home (reset/goto, sem chaves),
  botão físico de home, movimento manual, pulse guiding, abort.
- Meridian flip correto (escolha do lado do pilar por alcance + distância, waypoint).
- Limites de software vigiados continuamente (horizonte, meridiano, eixos).
- Posição persistida: nunca precisa de homing; park restaura a posição ao religar.
- Cobertura de testes no domínio e na aplicação; protocolos testados contra bytes reais.

**Não-objetivos (agora)**
- Modelo de apontamento multi-estrelas (deixar o ponto de extensão; sync de 1 estrela apenas).
- PEC, encoders absolutos, montagens alt-az/fork.
- Firmware do microcontrolador (Pico) — só a interface que permitirá escrevê-lo.
- Interface web própria.

**Anti-objetivos (seria falha mesmo funcionando)**
- Lógica de domínio dependente de GPIO/rede/relógio do sistema (impossível testar).
- Dois canais que movem os motores sem passar pelo mesmo serviço.
- Goto aceito sem base de posição confiável.
- Configuração espalhada em constantes no código.

## 3. Restrições

- Raspberry Pi com Raspberry Pi OS (Python ≥ 3.11; dev local em 3.14). Deve funcionar no Pi 5
  ⇒ `lgpio`, não `RPi.GPIO`/`pigpio`.
- Hardware atual: A4988 com MS1..MS3 fixos (passo inteiro), redução 99,5, motor 1,8°,
  pinos atuais: DEC step 2/dir 3, RA step 19/dir 26, botão de home 17. As chaves de fim de curso
  (pinos 4 e 16) deixam de ser usadas.
- Site: lat −20,3367°, lon −40,3351°, elev 6 m (vira configuração).

## 4. Lições do OnStepX incorporadas

| # | Problema | Como o OnStepX resolve | Como resolvemos |
|---|----------|------------------------|-----------------|
| 1 | Sistemas de coordenadas misturados | Pipeline motor→instrumento→montagem→observado→topocêntrico | `domain/geometry.py` (instrumento↔montagem), `astro/` (ICRS↔observado com refração via `erfa.atco13`), `motion/axis.py` (motor↔instrumento: backlash, microstep) |
| 2 | Lado do pilar | Calcula alvo E e W, verifica limites, escolhe por preferência e distância | `domain/pier.py` `PierSideSelector` |
| 3 | Meridian flip | Waypoint pela home ao trocar de lado; flip automático no limite | `application/goto.py` com waypoint; `application/limits_monitor.py` dispara flip |
| 4 | Limites | Monitor a 10 Hz, horizonte, meridiano, eixos (chaves opcionais no OnStep; não usadas aqui) | `domain/limits.py` (puro) + `LimitsMonitor` (10 Hz) |
| 5 | Confiança na posição | `StartupAuthority`: sem goto/sync antes de homing/park restaurado | `domain/state.py` `PositionTrust`; serviço recusa goto se não confiável |
| 6 | Park atômico | Grava posição antes do flag | `JsonStateStore` com escrita atômica (tmp + fsync + rename) |
| 7 | Goto robusto | Máquina de estados, alvo móvel, watchdog 15 s, abort com rampa | `GotoOperation` com estágios, alvo recalculado a cada tick, watchdog |
| 8 | Tracking preciso | Taxa = derivada da posição pela pipeline completa | `Tracker` em malha fechada: a cada tick, taxa = (posição requerida em t+Δ − posição atual)/Δ |
| 9 | Movimento do motor | Rampas, backlash, troca de microstep | `motion/profile.py` (trapezoidal), backlash em `Axis` |
| 10 | Vários canais | Processador de comandos único | `MountService` único; adaptadores só chamam seus métodos |
| 11 | Configurações corrompidas | Valida/limita ao carregar | Config tipada, validação explícita com mensagens claras |
| 12 | Data/hora | Bloqueia goto sem data/hora | `Clock` port; LX200/INDI/Alpaca podem informar hora/site |

### 4.1 Regra de precedência (pedido do autor)

Onde o código atual resolvia um problema de um jeito e o OnStepX de outro, **vale a solução
do OnStepX** sempre que aplicável ao nosso hardware:

| Tema | Código atual | Adotado (OnStepX) |
|------|--------------|-------------------|
| Convenção de eixos GEM | `espelhado` se HA ∈ (0,180]: `a1=HA+180`, `a2=180−dec` | `Transform::mountToInstrument`: lado EAST `a1=h, a2=d`; lado WEST `a1=h+180°`, `a2=180°−d` (norte) / `−180°−d` (sul) |
| Escolha do lado do pilar | só pelo sinal do HA | `Goto::setTarget`: calcula E e W, checa alcance nos limites, preferência (`BEST`/`EAST`/`WEST`/`*_ONLY`), escolhe o mais próximo; partindo da home, `h<0 → WEST` |
| Posição home | instrumento (0,0) | `Home::init`: `h = 90°`, `d = ±90°` (polo, contrapeso para baixo); sobrescrevível em config |
| Homing | vai até a chave, recua, aplica offset | **Sem homing por sensor** (padrão do OnStepX, sensores são opcionais): a montagem é ligada na home ou restaurada do park |
| Chaves de fim de curso | referência do homing | removidas (pedido do autor). O OnStepX as trata só como parada de segurança opcional |
| Debounce do botão de home | 7 de 10 leituras | `SenseInput`: estado aceito após ficar estável por N ms |
| Tracking | rajadas a cada 0,1 s somando HA | taxa contínua por derivada na pipeline (pontos ±1′ em HA, com refração), eixo segue alvo integrado |
| Início | homing com chaves sempre ao iniciar | Como no OnStepX: estacionado → restaura; senão assume que a montagem foi ligada na home (`assume_home`, padrão); `untrusted` exige sync/reset |
| Limites padrão | nenhum | horizonte −10°, ultrapassagem do meridiano 15° E/W, sync limitado perto do polo |

O que não tem equivalente no OnStepX (protocolo binário do Stellarium, gamepad e o
"voltar à posição inicial ao sair do modo manual") é mantido, este último como opção de config.

**Aviso de comissionamento:** como a convenção muda, os sentidos dos eixos (`reversed`) e os
ângulos da home precisam ser conferidos uma vez na montagem com `skywander diag`. O
procedimento fica em `docs/commissioning.md`.

## 5. Bugs atuais corrigidos

- Stellarium: nunca devolvia posição → agora envia `CurrentPosition` a 2 Hz.
- Stellarium: `recv(1024)` assumido como uma mensagem → framing correto por campo de tamanho.
- RA J2000 tratado como data atual → `erfa.atco13` aplica precessão, nutação, aberração, refração.
- Tracking em rajadas de 0,1 s competindo com o gamepad → rate contínuo, um único dono dos eixos.
- Homing a cada inicialização → nunca; posição vem do park ou da home assumida.

## 6. Abordagens consideradas

- **A. Núcleo Python + motores atrás de interface (escolhida).** Linguagem do autor, erfa pronto,
  protocolos baratos. Precisão dos passos limitada ao Linux, aceitável nas taxas atuais
  (≤ ~2 kHz) com thread dedicada de alta prioridade.
- **B. Tudo em C/C++.** Driver INDI nativo, mas Linux continua não-tempo-real e protocolos/HTTP custam muito mais. Ganho baixo.
- **C. Pi + microcontrolador (Pico em C) para passos.** Melhor timing e parada de emergência
  independente do Pi; exige hardware novo. **Fica como evolução:** um novo `AxisDriver` sem tocar no núcleo.

## 7. Arquitetura (hexagonal)

```
             ┌──────────────── adaptadores de entrada ───────────────┐
             │ Stellarium  LX200  INDI  Alpaca  Gamepad  (plugins)   │
             └───────────────────────┬───────────────────────────────┘
                                     │ chamam
                         ┌───────────▼───────────┐
                         │  application.MountService  (asyncio, dono único) │
                         │  Goto · Tracker · Park · LimitsMonitor            │
                         └───┬───────────────┬───────────────┬──────────────┘
                     domain (puro)     astro (port)     motion (port)
                  geometry/pier/limits  ErfaAstrometry   AxisDriver
                                                           ├ GpioStepDirDriver (lgpio)
                                                           ├ SimulatedDriver
                                                           └ (futuro) PicoSerialDriver
                         persistence port: StateStore → JsonStateStore
```

### 7.1 Pacotes (`src/skywander/`)

- `domain/` — **puro**, sem I/O, sem relógio:
  - `angles.py` — funções de normalização e conversão; **todos os ângulos são `float` em graus** (horas só nas bordas dos protocolos). Decisão: um tipo `Angle` encareceria toda a matemática sem pegar erros que os nomes e testes já pegam.
  - `coordinates.py` — `EquatorialCoordinate(ra, dec)`, `HourAngleCoordinate(ha, dec)`,
    `HorizontalCoordinate(alt, az)`, `AxisAngles(axis1, axis2)`.
  - `pier.py` — `PierSide` (EAST/WEST, semântica ASCOM), `PierSidePreference`, `PierSideSelector`.
  - `geometry.py` — `GemGeometry`: `to_axes(ha_dec, pier_side) -> AxisAngles` e inverso,
    idêntico ao `Transform` do OnStepX (seção 4.1), incluindo tolerância de polo que
    preserva o último lado do pilar.
  - `limits.py` — `MountLimits` (alt mínima, ultrapassagem do meridiano, faixas dos eixos)
    e `LimitPolicy.check_target()/check_position()` retornando violações tipadas.
  - `tracking.py` — `TrackingRate` (SIDEREAL, LUNAR, SOLAR, KING) e taxas em arcsec/s.
  - `state.py` — `MountState` (PARKED, IDLE, SLEWING, TRACKING, HOMING, PARKING, FAULT),
    `PositionTrust`, `MountStatus` (snapshot imutável para os adaptadores).
  - `errors.py` — hierarquia `MountError` (`NotTrusted`, `OutsideLimits`, `Parked`, `Busy`, `HardwareFault`).
- `astro/` — `Clock` (port; `SystemClock`, `FakeClock`), `Site`, `Astrometry` (port) e
  `ErfaAstrometry`: ICRS(J2000) ↔ observado (HA/Dec com refração), JNow ↔ ICRS, LST, alt/az.
- `motion/`
  - `driver.py` — port `AxisDriver`: `position_steps`, `set_velocity(steps_per_s)`,
    `move_to(steps, max_speed, accel)`, `stop(decel)`, `emergency_stop()`, `is_moving`,
    `limit_switch_active`, `set_position(steps)`, `close()`.
  - `profile.py` — planejador trapezoidal puro (usado pelos drivers de software).
  - `axis.py` — `Axis`: converte ângulo de instrumento ↔ passos (passos/rev, microsteps,
    redução, inversão, backlash) e expõe a API em ângulos para a aplicação.
  - `stepper_loop.py` — gerador de passos em thread dedicada (perf_counter + busy-wait
    curto, prioridade SCHED_FIFO se permitido), compartilhado pelos drivers de software.
  - `gpio.py` — `GpioStepDirDriver` (lgpio: STEP/DIR/ENABLE).
  - `simulated.py` — `SimulatedDriver` (sem thread: integra no tempo do `Clock`).
- `persistence/` — port `StateStore` + `JsonStateStore` (escrita atômica). Persiste
  posições de eixo em passos, park, lado do pilar, offset de sync.
- `application/`
  - `service.py` — `MountService`: **o único ponto de entrada**. Métodos async:
    `goto(coord)`, `sync(coord)`, `abort()`, `park()`, `unpark()`, `home()`,
    `set_tracking(on, rate)`, `move_axis(axis, rate)`, `pulse_guide(direction, ms)`,
    `set_park_position()`, `status()`. Serializa comandos com um lock; `abort()` sempre
    preempta. Roda um laço de controle a 10 Hz (tracking, limites, persistência periódica).
  - `goto.py` — `GotoOperation` (estágios: WAYPOINT → APPROACH → FINAL → SETTLE → DONE/ABORTED;
    alvo recalculado a cada tick; watchdog de progresso).
  - `tracker.py` — tracking em malha fechada.
  - `park.py` — park/unpark, goto home, reset at home.
  - `limits_monitor.py` — avalia `LimitPolicy` a cada tick; para movimento ou dispara flip automático.
- `adapters/` (entrada)
  - `stellarium/` — protocolo binário (porta 10001 padrão; 10000 para compatibilidade).
  - `lx200/` — servidor TCP LX200 (porta 9999): `:GR#`, `:GD#`, `:Sr`, `:Sd`, `:MS#`, `:CM#`,
    `:Q#`, `:Mn/s/e/w#`, `:Qn/s/e/w#`, `:RG/RC/RM/RS#`, `:hP#` (park), `:hR#` (unpark, como OnStep),
    `:hF#`/`:hC#` (home), `:Te/Td#` (tracking), `:GVP#`, `:GVN#`, `:Gt/Gg/St/Sg`, `:GC/GL/SC/SL/SG`, `:D#`, `:Mg{d}{ms}#` (pulse guide), `:U#`.
  - `indi/` — servidor de protocolo INDI (XML/TCP, porta 7624) expondo o dispositivo
    "SkyWander Mount" com propriedades padrão de telescópio (CONNECTION, EQUATORIAL_EOD_COORD,
    ON_COORD_SET, TELESCOPE_ABORT_MOTION, TELESCOPE_PARK, TELESCOPE_TRACK_STATE,
    TELESCOPE_TRACK_MODE, TELESCOPE_MOTION_NS/WE, TELESCOPE_SLEW_RATE,
    TELESCOPE_TIMED_GUIDE_NS/WE, GEOGRAPHIC_COORD, TIME_UTC, TELESCOPE_PIER_SIDE).
    Ekos conecta direto ou encadeia via `indiserver "SkyWander Mount"@pi:7624`.
  - `alpaca/` — ASCOM Alpaca (aiohttp) `ITelescopeV3` + management API + descoberta UDP 32227.
  - `button/` — botão físico em GPIO (lgpio, debounce por tempo) → ação configurável (padrão `goto_home`).
  - `gamepad/` — evdev (Linux): analógico → `move_axis` proporcional, botões mapeáveis
    (toggle manual, abort, park, tracking). Substitui pygame (sem SDL/display).
- `config/` — `AppConfig` (dataclasses) carregada de TOML, validada; exemplo em `config.example.toml`.
- `plugins.py` — descoberta de adaptadores e drivers por *entry points*
  (`skywander.frontends`, `skywander.drivers`) + registro dos embutidos.
- `bootstrap.py` / `__main__.py` — composição (*composition root*), sinais, encerramento limpo.
  CLI: `skywander run`, `skywander diag pins`, `skywander diag jog <axis> <deg>`.

### 7.2 Contrato de plugin de entrada

```python
class Frontend(Protocol):
    name: str
    async def start(self, mount: MountService) -> None: ...
    async def stop(self) -> None: ...
```
Fábrica registrada: `def create(config: Mapping[str, Any]) -> Frontend`. Habilitado em
`[frontends.<nome>]` do TOML. Drivers de motor seguem o mesmo padrão (`create(config) -> AxisDriver`).

### 7.3 Concorrência

Um único event loop asyncio. Adaptadores são tarefas asyncio. Hardware de passos roda em
uma thread por driver; a comunicação com ela é por estado atômico (alvo/velocidade sob
`threading.Lock`), nunca por chamadas bloqueantes no loop. Nenhum `time.sleep` no loop.

### 7.4 Confiança de posição e boot (sem chaves de fim de curso, como no OnStepX padrão)

As chaves de fim de curso usadas hoje no homing **saem do projeto** (pedido do autor). A posição
vem sempre de um destes caminhos:

1. Estado gravado com `parked=True` → posição restaurada, TRUSTED, estado PARKED.
2. Estado gravado com `parked=False` (a sessão anterior terminou sem park, por queda ou
   reinício): **UNKNOWN**, nunca assume a home — a montagem pode estar em qualquer lugar.
3. Sem estado gravado, conforme `startup.mode`:
   - `assume_home` (**padrão**, comportamento padrão do OnStepX): eixos = posição home
     (polo, contrapeso para baixo), TRUSTED. O usuário liga a montagem nessa posição e depois
     faz sync numa estrela.
   - `untrusted`: UNKNOWN; goto/park recusados até `reset_at_home()` ou `sync()`.
3. `reset_at_home()` (`:hF#`, INDI/Alpaca FindHome): declara a posição atual como home
   (OnStep "reset at home").
4. `goto_home()` (`:hC#`, botão físico, gamepad): leva a montagem até a home (exige TRUSTED).
5. Movimento manual sempre permitido.

O **botão físico de home** continua: adaptador `button` (GPIO com debounce por tempo, ação
configurável, padrão `goto_home`).

### 7.5 Tracking

O serviço mantém o **alvo rastreado** em ICRS. A cada tick (10 Hz) calcula a posição de
eixo requerida em `t + 1 s` (pela astrometria completa com refração) e define a velocidade
de cada eixo como `(requerida − atual) / 1 s`, limitada. Taxas não-siderais deslocam o RA
do alvo (lunar/solar/King). Movimento manual soma offset e, ao parar, redefine o alvo a
partir da posição atual. Isso corrige deriva acumulada (malha fechada no contador de passos).

### 7.6 Configuração (TOML)

```toml
[site]       latitude, longitude, elevation, pressure_hpa, temperature_c
[mount]      pier_side_preference, meridian_flip_waypoint, auto_meridian_flip, goto_rate_deg_s, accel_deg_s2, guide_rate_sidereal
[limits]     min_altitude_deg, meridian_overshoot_deg, axis1_min/max_deg, axis2_min/max_deg
[axes.ra|dec] driver="gpio", step_pin, dir_pin, enable_pin?,
             motor_steps_per_rev=200, microsteps=1, gear_ratio=99.5, reversed, backlash_steps,
             max_rate_deg_s, acceleration_deg_s2
[startup]    mode = "assume_home" | "untrusted"
[state]      path
[frontends.stellarium] port=10000 ; [frontends.lx200] port=9999 ; [frontends.indi] port=7624
[frontends.alpaca] port=11111 ; [frontends.gamepad] device?, deadzone, buttons...
[frontends.button] pin=17, active_low=true, debounce_ms=50, action="goto_home"
```

## 8. Testes

- `pytest` + `pytest-asyncio`; domínio e aplicação testados com `SimulatedDriver` + `FakeClock`.
- Astrometria validada contra valores de referência (erfa) com tolerância.
- Protocolos: testes de parsing/serialização com bytes reais e testes de integração via socket local.
- `ruff` + `mypy --strict` no pacote.

## 9. Deploy

`deploy.sh` reescrito: venv, `pip install .[pi]`, `/etc/skywander/config.toml`, serviço systemd
`python -m skywander run --config ...`, `CAP_SYS_NICE` para prioridade da thread de passos.
`.env` sai do git; `config.example.toml` documenta tudo.

## 10. Decisões tomadas pelo Claude (revisar)

- Python (não C) para o núcleo; C reservado ao futuro firmware de microcontrolador.
- Código em inglês (padrão dos protocolos INDI/ASCOM), documentação em português.
- `lgpio` no lugar de `RPi.GPIO`/`RpiMotorLib`; `evdev` no lugar de `pygame`.
- INDI implementado como servidor de protocolo dentro do daemon (não como driver stdio),
  porque o daemon é o dono do hardware; encadeável via indiserver.
- Convenção geométrica, home e limites seguem o OnStepX (seção 4.1); home e park configuráveis; sem chaves de fim de curso.
- Código legado (`main.py`, `telescope_control.py`, `domain/`, `shared/`, `debugg/`, `testra.py`,
  `testdec.py`) é removido; diagnósticos viram subcomandos `skywander diag`.

## 11. Deixado ao implementador

Nomes internos, divisão fina de módulos, formato exato de logs, valores padrão finos de
aceleração (começar conservador: 2°/s², goto 3°/s).
