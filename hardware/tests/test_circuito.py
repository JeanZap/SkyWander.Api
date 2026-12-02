from gerador.circuito import build

# Pino físico do header de 40 vias -> net esperada (spec §5.2)
MAPA_PI = {
    3: "DEC_STEP",   # GPIO2
    5: "DEC_DIR",    # GPIO3
    11: "DEC_EN",    # GPIO17
    35: "RA_STEP",   # GPIO19
    37: "RA_DIR",    # GPIO26
    13: "RA_EN",     # GPIO27
    40: "BTN_PARK",  # GPIO21
    38: "LED_STATUS",  # GPIO20
    2: "+5V",
    4: "+5V",
    1: "+3V3",
    17: "+3V3",
}
GND_PI = {6, 9, 14, 20, 25, 30, 34, 39}


def _pi(c):
    return c.part("U4")


def test_mapa_de_pinos_do_pi():
    pi = _pi(build())
    for fisico, net in MAPA_PI.items():
        assert pi.nets[str(fisico)] == net, fisico
    for fisico in GND_PI:
        assert pi.nets[str(fisico)] == "GND", fisico


def test_nomes_dos_pinos_do_pi_batem_com_gpio():
    pi = _pi(build())
    nomes = {p.number: p.name for p in pi.symbol.pins}
    assert nomes["3"] == "GPIO2"
    assert nomes["5"] == "GPIO3"
    assert nomes["11"] == "GPIO17"
    assert nomes["13"] == "GPIO27"
    assert nomes["35"] == "GPIO19"
    assert nomes["37"] == "GPIO26"
    assert nomes["38"] == "GPIO20"
    assert nomes["40"] == "GPIO21"


def test_antigas_chaves_de_fim_de_curso_livres():
    pi = _pi(build())
    assert "7" in pi.nc   # GPIO4
    assert "36" in pi.nc  # GPIO16


def test_toda_net_tem_pelo_menos_duas_conexoes():
    nets = build().nets()
    sozinhas = {n: c for n, c in nets.items() if len(c) < 2}
    assert sozinhas == {}


def test_todo_pino_tem_net_ou_nc():
    for part in build().parts:
        for pin in part.symbol.pins:
            ligado = pin.number in part.nets
            nc = pin.number in part.nc
            assert ligado != nc, f"{part.ref}.{pin.number}"


def test_referencias_unicas():
    refs = [p.ref for p in build().parts]
    assert len(refs) == len(set(refs))


def _pares(c):
    return [
        (p.symbol.name, p.value, frozenset(p.nets.values()))
        for p in c.parts
        if len(p.symbol.pins) == 2
    ]


def test_pull_ups_de_enable_e_botao():
    pares = _pares(build())
    for net in ("DEC_EN", "RA_EN", "BTN_PARK"):
        assert ("R", "10k", frozenset({"+3V3", net})) in pares, net
    assert ("C", "100nF", frozenset({"BTN_PARK", "GND"})) in pares


def test_drivers_com_vm_vio_e_capacitor_de_volume():
    c = build()
    for ref, eixo in (("U1", "DEC"), ("U2", "RA")):
        u = c.part(ref)
        assert u.nets["16"] == "+12V"
        assert u.nets["10"] == "+3V3"
        assert u.nets["1"] == f"{eixo}_EN"
        assert u.nets["7"] == f"{eixo}_STEP"
        assert u.nets["8"] == f"{eixo}_DIR"
    grandes = [p for p in c.parts if p.symbol.name == "CP" and p.value.startswith("100uF")]
    assert len(grandes) == 2
    assert all(set(p.nets.values()) == {"+12V", "GND"} for p in grandes)


def test_jumpers_de_microstep_ligam_3v3_ms_gnd():
    c = build()
    jps = [p for p in c.parts if p.symbol.name == "SJ3"]
    assert sorted(p.nets["2"] for p in jps) == ["DEC_MS1", "DEC_MS2", "RA_MS1", "RA_MS2"]
    for p in jps:
        assert p.nets["1"] == "+3V3" and p.nets["3"] == "GND"
