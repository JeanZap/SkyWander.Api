"""Round-trip: lê o .lib e o .sch gerados e reconstrói a conectividade só pela geometria."""
import re
from collections import defaultdict

from gerador.circuito import build
from gerador.kicad5 import write_lib, write_sch, LIB_NAME


def _parse_lib(texto):
    pinos = {}
    atual = None
    for linha in texto.splitlines():
        if linha.startswith("DEF "):
            atual = linha.split()[1]
            pinos[atual] = {}
        elif linha.startswith("X ") and atual:
            campos = linha.split()
            pinos[atual][campos[2]] = (int(campos[3]), int(campos[4]))
    return pinos


def _parse_sch(texto):
    comps, wires, labels, ncs = [], [], [], []
    linhas = texto.splitlines()
    i = 0
    while i < len(linhas):
        linha = linhas[i]
        if linha == "$Comp":
            bloco = []
            while linhas[i] != "$EndComp":
                bloco.append(linhas[i])
                i += 1
            nome, ref = next(l for l in bloco if l.startswith("L ")).split()[1:3]
            x, y = map(int, next(l for l in bloco if l.startswith("P ")).split()[1:3])
            comps.append((nome, ref, x, y))
        elif linha == "Wire Wire Line":
            i += 1
            wires.append(tuple(map(int, linhas[i].split())))
        elif linha.startswith("Text Label "):
            x, y = map(int, linha.split()[2:4])
            i += 1
            labels.append((x, y, linhas[i].strip()))
        elif linha.startswith("NoConn "):
            ncs.append(tuple(map(int, linha.split()[2:4])))
        i += 1
    return comps, wires, labels, ncs


def _conectividade():
    c = build()
    lib = _parse_lib(write_lib(c.symbols()))
    comps, wires, labels, ncs = _parse_sch(write_sch(c))
    pontas = {}
    for nome, ref, x, y in comps:
        simbolo = nome.split(":")[1]
        for numero, (px, py) in lib[simbolo].items():
            pontas[(x + px, y - py)] = (ref, numero)
    label_em = {(x, y): t for x, y, t in labels}
    nets = defaultdict(set)
    for x1, y1, x2, y2 in wires:
        for pino, outro in (((x1, y1), (x2, y2)), ((x2, y2), (x1, y1))):
            if pino in pontas and outro in label_em:
                nets[label_em[outro]].add(pontas[pino])
    return c, nets, comps, ncs, pontas, lib


def test_todos_os_componentes_tem_simbolo_na_lib():
    c, _, comps, _, _, lib = _conectividade()
    for nome, ref, _, _ in comps:
        assert nome.startswith(LIB_NAME + ":")
        assert nome.split(":")[1] in lib, ref


def test_conectividade_geometrica_igual_ao_modelo():
    c, nets, *_ = _conectividade()
    esperado = {n: set(v) for n, v in c.nets().items()}
    assert dict(nets) == esperado


def test_nc_marcados_em_pontas_de_pino():
    c, _, _, ncs, pontas, _ = _conectividade()
    marcados = {pontas[p] for p in ncs}
    esperado = {(p.ref, n) for p in c.parts for n in p.nc}
    assert marcados == esperado


def test_coordenadas_no_grid_de_50_mils():
    texto = write_sch(build())
    for linha in texto.splitlines():
        if re.match(r"^\t\d+ +\d+ +\d+ +\d+$", linha) or linha.startswith("P "):
            for n in re.findall(r"\d+", linha):
                assert int(n) % 50 == 0, linha


def test_cache_lib_tem_nomes_prefixados():
    c = build()
    cache = write_lib(c.symbols(), prefix=LIB_NAME + "_")
    assert f"DEF {LIB_NAME}_TMC2209_MOD " in cache
