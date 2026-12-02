# Adendo: waypoint anti-horizonte no flip e modelo de apontamento multi-estrelas

Data: 2026-12-02 · Complementa `2026-12-02-overhaul-design.md` · Regra: onde houver, vale o OnStepX.

## 1. Waypoint anti-horizonte (OnStepX `Goto::waypoint`)

Hoje um goto que troca de lado do pilar passa pela home. O OnStepX, antes da home, pode inserir um
ponto que afasta o tubo do horizonte. Regras, com `current` = posição atual (HA, Dec, altitude) no
lado atual do pilar, `home` = posição home em coordenadas de montagem (h = 90°, d = polo):

- Se `home.h == 0` → sem waypoint extra.
- `h120 = 120°` e `h135 = 135°` se o lado atual for WEST; `60°` e `45°` se for EAST
  (OnStepX: `Deg180 − d` para o lado leste).
- Se `altitude < 10°` e `|HA de partida| > 90°` → waypoint `(h120, polo)`.
- Senão, se `altitude < 20°` e `|latitude| < 45°` e
  (norte: `dec ≤ 90° − lat`; sul: `dec ≥ −90° − lat`) → waypoint `(h135, polo)`.
- O waypoint vira eixos com a fórmula do lado EAST (`axis1 = h`, `axis2 = polo`), **independente do lado
  atual** — no OnStepX o destino é a posição home, cujo lado do pilar é `NONE`, e `mountToInstrument`
  trata `NONE` como EAST. Resultado simétrico em torno da home (eixo1 = 90°): 60° partindo do lado
  EAST, 120° partindo do lado WEST. Depois vem a home e o alvo.
- Vale para goto, goto_home e park sempre que o lado do pilar muda e `meridian_flip_waypoint` está ligado.

## 2. Modelo de apontamento (OnStepX `GeoAlign`, montagem equatorial alemã)

### Termos e equações (iguais ao OnStepX; ângulos em radianos internamente)

Coordenadas de montagem `(a1, a2) = (h, d)`, `p = +1` lado EAST, `−1` lado WEST, latitude φ.

Correção montagem → observado (`mountToObservedPlace`):
```
a1 += IH ;  a2 += ID * (−p)                    # índices
DO_h = DO / cos a2 * p                         # cone
PD_h = −PD * tan a2 * p                        # não-perpendicularidade dos eixos
DF_d = −DF * (cos φ cos a1 + sin φ tan a2)     # flexão do eixo DEC
TF_h = TF * cos φ sin a1 / cos a2              # flexão do tubo
TF_d = TF * (cos φ cos a1 sin a2 − sin φ cos a2)
PZ/PA (polar azimute/altitude):
  c1 = −PZ cos a1 tan a2 + PA sin a1 tan a2
  c2 = +PZ sin a1        + PA cos a1
observado = (a1 − (c1 + PD_h + DO_h + TF_h),  a2 − (c2 + DF_d + TF_d))
```
O inverso (observado → montagem) é a iteração de ponto fixo do OnStepX (até 16 passes,
tolerância 0,125″, guarda a 1′ do polo; se não convergir usa só os índices), seguida de
`a1 −= IH ; a2 −= ID * (−p)`. Termos de runout em cosseno (hca/dca) ficam em zero, como o OnStepX
os deixa no ajuste.

### Termos ajustados por número de estrelas (OnStepX `autoModel`)

| Estrelas | Termos |
|---|---|
| 1 | só sync (sem modelo) |
| 2 | IH, ID, PZ, PA |
| 3–4 | + DO (cone) |
| ≥ 5 (máx. 9) | + PD, DF, TF |

### Ajuste

Mesmo objetivo do OnStepX (minimizar a soma dos quadrados dos resíduos, o de a1 ponderado por
cos(dec real)), mas resolvido por **mínimos quadrados (Gauss-Newton, numpy)** em vez da busca em grade
— a busca em grade existe no OnStepX por limitação de microcontrolador; o modelo e o critério são
os mesmos. Coeficientes limitados aos `AlignBounds` do OnStepX (polar 32768″, cone 16384″,
orto 512″, flexões 512″/256″); ajuste fora dos limites ou mal condicionado é recusado.

### Fluxo (OnStepX `:A n#` / `:A+#`)

- `align_start(n)` (2…9): zera o modelo e abre uma sessão de n estrelas.
- Para cada estrela: o cliente faz goto, o usuário centraliza, e então:
  - `align_add_star(target=None)` usa o último alvo de goto como posição real; ou
  - um **sync** durante a sessão vira `align_add_star(target)`.
  - A 1ª estrela também faz o sync normal (OnStepX `requestSync` na estrela 1).
- Ao completar n estrelas: ajusta, ativa e grava o modelo. `align_clear()` remove.
- O modelo é aplicado em **toda** conversão eixos ↔ observado (goto, sync, tracking, limites,
  status), por estar dentro de `GemGeometry`.
- Persistência: `pointing_model.json` ao lado do arquivo de estado; carregado no boot.

### Exposição nos protocolos

- LX200 (OnStepX): `:A2#`…`:A9#` inicia, `:A+#` adiciona estrela, `:AC#` limpa (resposta `1`/`0`).
- INDI: `ALIGN_STARS` (número 2–9), `ALIGN_ACTION` (START, ADD, CLEAR) e `ALIGN_STATUS` (texto, ro).
- Alpaca: `action` com `Align.Start` (parâmetro = n), `Align.AddStar`, `Align.Clear`; listados em
  `supportedactions`. Sync durante a sessão também adiciona estrela.
- `MountStatus.alignment`: estrelas registradas/esperadas, modelo ativo, RMS do ajuste e termos.
