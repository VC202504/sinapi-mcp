"""Faixas do Acórdão 2622/2013-TCU-Plenário e robustez do cálculo de BDI.

BDI global: subitem 9.1. Parcelas (AC, SG, R, DF, L): subitem 9.2.1.
Os valores abaixo foram conferidos no texto oficial do acórdão; um dígito trocado em FAIXAS_TCU deve falhar aqui.
"""

import math
import re

import pytest

from sinapi_mcp import bdi, servidor

# tipo → componente → (1º quartil, médio, 3º quartil), em %
# 9.1 = BDI; 9.2.1 = demais parcelas
FAIXAS_OFICIAIS = {
    "edificacoes": {
        "BDI": (20.34, 22.12, 25.00),  # 9.1
        "AC": (3.00, 4.00, 5.50), "SG": (0.80, 0.80, 1.00), "R": (0.97, 1.27, 1.27),
        "DF": (0.59, 1.23, 1.39), "L": (6.16, 7.40, 8.96),  # 9.2.1
    },
    "rodovias_ferrovias": {
        "BDI": (19.60, 20.97, 24.23),  # 9.1
        "AC": (3.80, 4.01, 4.67), "SG": (0.32, 0.40, 0.74), "R": (0.50, 0.56, 0.97),
        "DF": (1.02, 1.11, 1.21), "L": (6.64, 7.30, 8.69),  # 9.2.1
    },
    "saneamento": {
        "BDI": (20.76, 24.18, 26.44),  # 9.1
        "AC": (3.43, 4.93, 6.71), "SG": (0.28, 0.49, 0.75), "R": (1.00, 1.39, 1.74),
        "DF": (0.94, 0.99, 1.17), "L": (6.74, 8.04, 9.40),  # 9.2.1
    },
    "energia": {
        "BDI": (24.00, 25.84, 27.86),  # 9.1
        "AC": (5.29, 5.92, 7.93), "SG": (0.25, 0.51, 0.56), "R": (1.00, 1.48, 1.97),
        "DF": (1.01, 1.07, 1.11), "L": (8.00, 8.31, 9.51),  # 9.2.1
    },
    "portuarias": {
        "BDI": (22.80, 27.48, 30.95),  # 9.1
        "AC": (4.00, 5.52, 7.85), "SG": (0.81, 1.22, 1.99), "R": (1.46, 2.32, 3.16),
        "DF": (0.94, 1.02, 1.33), "L": (7.14, 8.40, 10.43),  # 9.2.1
    },
    "fornecimento": {
        "BDI": (11.10, 14.02, 16.80),  # 9.1
        "AC": (1.50, 3.45, 4.49), "SG": (0.30, 0.48, 0.82), "R": (0.56, 0.85, 0.89),
        "DF": (0.85, 0.85, 1.11), "L": (3.50, 5.11, 6.22),  # 9.2.1
    },
}

_QUARTIS = ("1º quartil", "médio", "3º quartil")
_CASOS_FAIXA = [
    (tipo, comp, i, esperado)
    for tipo, comps in FAIXAS_OFICIAIS.items()
    for comp, tripla in comps.items()
    for i, esperado in enumerate(tripla)
]


def test_seis_tipos_de_obra_e_seis_componentes():
    assert set(bdi.FAIXAS_TCU) == set(FAIXAS_OFICIAIS)
    for tipo, comps in FAIXAS_OFICIAIS.items():
        assert set(bdi.FAIXAS_TCU[tipo]) == set(comps) == {"AC", "SG", "R", "DF", "L", "BDI"}


@pytest.mark.parametrize("tipo, componente, indice, esperado", _CASOS_FAIXA,
                         ids=[f"{t}-{c}-{_QUARTIS[i]}" for t, c, i, _ in _CASOS_FAIXA])
def test_faixa_tcu_confere_com_o_acordao(tipo, componente, indice, esperado):
    """Cada célula: subitem 9.1 (BDI) ou 9.2.1 (parcelas) do Acórdão 2622/2013-TCU-Plenário."""
    obtido = bdi.FAIXAS_TCU[tipo][componente][indice]
    subitem = "9.1" if componente == "BDI" else "9.2.1"
    assert obtido == esperado, (
        f"{tipo} {componente} {_QUARTIS[indice]}: código {obtido}, acórdão {esperado} (subitem {subitem})"
    )


def test_risco_energia_terceiro_quartil_e_1_97_nao_2_97():
    """Subitem 9.2.1: risco em energia elétrica = 1,00 / 1,48 / 1,97 %."""
    assert bdi.FAIXAS_TCU["energia"]["R"] == (1.00, 1.48, 1.97)
    r = bdi.calcular(ac=5.92, sg=0.51, r=2.50, df=1.07, lucro=8.31, iss=2.5, tipo_obra="energia")
    assert r.situacao["R"] == "acima"
    r = bdi.calcular(ac=5.92, sg=0.51, r=1.97, df=1.07, lucro=8.31, iss=2.5, tipo_obra="energia")
    assert r.situacao["R"] == "dentro"


@pytest.mark.parametrize("rotulo, kwargs", [
    ("administração central (AC)", {"ac": -0.1}),
    ("seguro e garantia (SG)", {"sg": -1}),
    ("risco (R)", {"r": -0.01}),
    ("despesas financeiras (DF)", {"df": -2}),
    ("lucro (L)", {"lucro": -3}),
    ("PIS", {"pis": -0.65}),
    ("COFINS", {"cofins": -3}),
    ("ISS", {"iss": -2.5}),
    ("CPRB", {"cprb": -4.5}),
])
def test_recusa_componente_negativo(rotulo, kwargs):
    base = dict(ac=4.0, sg=0.8, r=1.27, df=1.23, lucro=7.4, iss=2.5)
    base.update(kwargs)
    with pytest.raises(ValueError, match=re.escape(f"{rotulo} não pode ser negativo")):
        bdi.calcular(**base)


@pytest.mark.parametrize("ruim", [math.nan, math.inf, -math.inf])
@pytest.mark.parametrize("chave, rotulo", [
    ("ac", "administração central (AC)"),
    ("sg", "seguro e garantia (SG)"),
    ("r", "risco (R)"),
    ("df", "despesas financeiras (DF)"),
    ("lucro", "lucro (L)"),
    ("pis", "PIS"),
    ("cofins", "COFINS"),
    ("iss", "ISS"),
    ("cprb", "CPRB"),
])
def test_recusa_nan_e_infinito(chave, rotulo, ruim):
    args = dict(ac=4.0, sg=0.8, r=1.27, df=1.23, lucro=7.4, iss=2.5)
    args[chave] = ruim
    with pytest.raises(ValueError, match=re.escape(f"{rotulo} deve ser um número finito")):
        bdi.calcular(**args)


def test_nan_nao_e_classificado_como_dentro():
    with pytest.raises(ValueError, match="número finito"):
        bdi.calcular(ac=math.nan, sg=0.8, r=1.27, df=1.23, lucro=7.4, iss=2.5)


def test_avisa_quando_iss_nao_e_informado():
    r = bdi.calcular(ac=4.0, sg=0.8, r=1.27, df=1.23, lucro=7.4)
    assert r.avisos and "9.3.2.3" in r.avisos[0] and "ISS não informado" in r.avisos[0]
    r = bdi.calcular(ac=4.0, sg=0.8, r=1.27, df=1.23, lucro=7.4, iss=2.5)
    assert r.avisos == []
    texto = servidor.calcular_bdi(4, 0.8, 1.27, 1.23, 7.4)
    assert "BDI =" in texto and "9.3.2.3" in texto
    texto = servidor.calcular_bdi(4, 0.8, 1.27, 1.23, 7.4, iss=2.5)
    assert "BDI =" in texto and "9.3.2.3" not in texto


def test_calcular_bdi_repassa_erro_de_entrada():
    assert "não pode ser negativo" in servidor.calcular_bdi(-1, 0.8, 1.27, 1.23, 7.4, iss=2.5)
    assert "número finito" in servidor.calcular_bdi(4, 0.8, math.nan, 1.23, 7.4, iss=2.5)


def test_tributos_iguais_ou_acima_de_100_continuam_recusados():
    with pytest.raises(ValueError, match="tributos somam 100"):
        bdi.calcular(ac=4.0, sg=0.8, r=1.27, df=1.23, lucro=7.4, pis=50, cofins=50, iss=0)
