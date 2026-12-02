# Placa controladora — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Gerar o esquemático da placa controladora em formato KiCad 5 (legado), importável no EasyEDA Standard 6.5, mais BOM.

**Architecture:** Um script Python sem dependências descreve componentes (símbolos + pinos) e nets; escritores geram `skywander.lib`, `skywander-cache.lib` e `skywander.sch` (cada pino com fio curto + label de net, sem fiação manual) e um ZIP para importação. O layout da PCB é feito no EasyEDA a partir do esquemático (conversão + posicionamento + roteamento), não gerado.

**Tech Stack:** Python 3.10 (stdlib), pytest.

**Spec:** `docs/superpowers/specs/2026-12-02-placa-controladora-design.md`

## Global Constraints

- Pinos BCM: DEC step 2/dir 3/EN 17; RA step 19/dir 26/EN 27; botão 21; LED 20.
- EN ativo LOW com pull-up 10 k para 3V3. Botão ativo LOW, pull-up 10 k + 100 nF.
- TMC2209 MS1=MS2=alto (1/16) via jumper de solda de 3 pads.
- Sem chaves de fim de curso.
- Formato KiCad 5 legado; tudo no ZIP com os símbolos.

## Review Focus

- Pino do Pi ligado ao GPIO errado → teste que confere cada GPIO do mapa contra o número físico do header.
- Net com uma única conexão (fio solto no esquemático) → teste que toda net tem ≥ 2 pinos.
- Pino de símbolo sem net e sem marcação NC → teste de cobertura de pinos.
- Componente no `.sch` sem símbolo no `.lib` (importação quebra) → teste cruzado.
- Label fora da ponta do fio (não conecta) → teste geométrico label↔fio↔pino.

---

### Task 1: Gerador + circuito + testes

**Files:**
- Create: `hardware/gerador/modelo.py` (Symbol, Pin, Part, Circuit)
- Create: `hardware/gerador/kicad5.py` (`write_lib(symbols) -> str`, `write_sch(circuit) -> str`)
- Create: `hardware/gerador/circuito.py` (`build() -> Circuit`, conforme spec §5)
- Create: `hardware/gerar.py` (CLI: gera `hardware/kicad/*` e `hardware/skywander-placa-kicad.zip`, `hardware/bom.csv`)
- Test: `hardware/tests/test_circuito.py`, `hardware/tests/test_kicad5.py`

- [ ] Testes do Review Focus + mapa de pinos; rodar (falham).
- [ ] Implementar modelo, circuito, escritores; `python -m pytest hardware/tests -q` passa.
- [ ] Rodar `python hardware/gerar.py`; arquivos gerados.

### Task 2: Guia de importação

- Create: `hardware/README.md`: importar no EasyEDA Std, atribuir footprints (tabela), converter para PCB, regras de layout do spec §5.5, pinagens a conferir em datasheet.
