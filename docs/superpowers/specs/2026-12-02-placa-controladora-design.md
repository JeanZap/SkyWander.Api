# SkyWander — Placa controladora (PCB): design

Data: 2026-12-02 · Status: aguardando aprovação

## 1. Intenção

Substituir a montagem atual (Pi + módulos A4988 + fios/jumpers) por **uma única placa**
compacta, com tudo soldado, para **acabar com os maus contatos** e deixar a solução final
menor. O projeto será aberto/editado no **EasyEDA** (Pro) e fabricado na JLCPCB.

## 2. Objetivos, não-objetivos, anti-objetivos

**Objetivos**
- Raspberry Pi Zero 2 W soldado direto na placa (sem conector entre Pi e circuito).
- Dois drivers de motor de passo soldados (sem soquete).
- Entradas de motor e alimentação por conectores com trava.
- Uma única fonte de 12 V alimenta motores e Pi.
- Compatível com o software do overhaul (`docs/superpowers/specs/2026-12-02-overhaul-design.md`)
  via configuração de pinos.

**Não-objetivos**
- Chaves de fim de curso ou qualquer sensor de posição (removidos por decisão do usuário).
- Microcontrolador dedicado (Pico) — fica para uma revisão futura.
- Encoders, PEC, sensores ambientais.

**Anti-objetivos (falha mesmo funcionando)**
- Qualquer ligação por jumper Dupont, soquete fêmea ou fio solto entre partes da placa.
- Motores energizados/andando sozinhos durante o boot do Pi.
- Wi-Fi do Zero degradado pela própria placa.

## 3. Restrições

- Motores atuais: 1,8°/passo, redução 99,5, 12 V.
- Pi Zero 2 W: alimentação 5 V pelo header (pinos 2/4), ~1 A + periféricos USB.
- Pinos atuais de STEP/DIR mantidos para não mudar a configuração existente.

## 4. Abordagens consideradas

**Montagem do Pi**
- A. Placa HAT encaixada em Pi 4/5 — Pi removível, mas mantém um conector por pressão.
- **B. Pi Zero 2 W soldado (escolhida pelo usuário)** — zero conectores entre Pi e circuito, a mais compacta.
- C. Compute Module — conector de alta densidade, caro e complexo; exagero.

**Formato de entrega para o EasyEDA** (decisão do Claude)
- **Projeto KiCad (esquemático + PCB) gerado e importado no EasyEDA Pro (escolhida)** — formato
  aberto, bem documentado, importação suportada; componentes com código LCSC.
- Arquivo nativo EasyEDA (JSON) — formato pouco documentado, alto risco de não abrir certo.
- Só netlist + BOM para o usuário desenhar — transfere a maior parte do trabalho ao usuário.

## 5. Decisões

### 5.1 Drivers: TMC2209 (módulo, soldado) em vez de A4988
- Mesmos sinais STEP/DIR/EN. Microstepping **1/16** (MS1=MS2=alto) com interpolação 1/256.
- Motivo: em passo inteiro cada passo vale ~65″; tracking sideral (15″/s) dá um tranco a cada
  ~4 s. Em 1/16 → ~4″/passo, tracking liso, motor silencioso e frio.
- MS1/MS2 em **jumpers de solda** (padrão 1/16) para permitir outro modo sem refazer a placa.
- Corrente ajustada no trimpot do módulo (Vref). PDN_UART não usado nesta revisão.
- Impacto no software: `microsteps = 16` em `[axes.ra|dec]`.

### 5.2 Mapa de pinos (BCM)

| Função | GPIO | Notas |
|---|---|---|
| DEC STEP | 2 | mantido |
| DEC DIR | 3 | mantido |
| DEC EN | 17 | novo; ativo em LOW; pull-up 10 k → motor desligado no boot |
| RA STEP | 19 | mantido |
| RA DIR | 26 | mantido |
| RA EN | 27 | novo; ativo em LOW; pull-up 10 k |
| Botão park/desligar | 21 | novo; ativo em LOW; pull-up 10 k + 100 nF (debounce RC) |
| LED de status | 20 | novo; ativo em HIGH; resistor 1 k |
| (livres) | 4, 16 | antigas chaves de fim de curso |

GPIO 2/3 têm pull-up de 1,8 k no próprio Pi; inofensivo porque EN mantém o driver desligado
até o software habilitar.

### 5.3 Alimentação
- Entrada 12 V por borne com parafuso 5,08 mm (2 vias).
- Fusível rearmável (~3 A, dimensionar pela corrente dos motores) + proteção contra polaridade
  invertida por P-MOSFET.
- Regulador buck 12 V → 5 V / 3 A (on-board, peças LCSC básicas) alimentando o Zero pelo header
  e a porta USB.
- 100 µF/35 V eletrolítico + 100 nF junto ao VMOT de cada driver.

### 5.4 Conectores e interface
- Motores: JST-XH 4 vias com trava (um por eixo).
- USB-A para gamepad com fio, ligado às trilhas de teste USB (D+/D−) do Zero 2 W.
- Botão tátil e LED na borda da placa.

### 5.5 Layout
- Zero 2 W soldado pelo header de 40 pinos (pinos atravessando as duas placas).
- Área **sem cobre** (todas as camadas) sob a antena do Zero, de preferência na borda da placa.
- Drivers com área de cobre/vias térmicas para dissipação; motores e 12 V longe da antena.
- Furos de fixação M2.5/M3 nos cantos.
- Fabricação: JLCPCB, 2 camadas, montagem SMD dos passivos/regulador; usuário solda Zero,
  módulos TMC2209 e conectores.

## 6. Impacto no software (overhaul)

- **Sem chaves de fim de curso:** `home()` por chave deixa de existir (ou passa a mover para o
  park gravado). Confiança de posição vem só de **park restaurado** ou **sync**.
  Isso torna essencial estacionar antes de desligar → botão do GPIO 21 aciona park + shutdown.
- `limit_pin`/`limit_active_low` saem da config (ou viram opcionais sem uso).
- `enable_pin` passa a existir (17 DEC, 27 RA), ativo em LOW; desabilitar quando estacionado.
- `microsteps = 16`.
- LED de status no GPIO 20 (estacionado / rastreando / erro).
- Plataforma alvo: Pi Zero 2 W (Raspberry Pi OS 64-bit, `lgpio` funciona).

## 7. Deixado ao implementador

- Escolha exata das peças (regulador, MOSFET, fusível) dentro das peças básicas LCSC.
- Posição exata dos pads de teste USB do Zero 2 W — **confirmar no desenho mecânico oficial**;
  se inviável, trocar por um cabo micro-USB curto fixado (registrar como risco).
- Dimensões finais da placa e roteamento.
