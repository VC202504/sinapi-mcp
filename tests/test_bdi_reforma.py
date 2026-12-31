"""Regime atual e regime de transição da reforma tributária no cálculo do BDI."""

import pytest

from sinapi_mcp import bdi, servidor

BASE = dict(ac=4.0, sg=0.8, r=1.27, df=1.23, lucro=7.4, iss=2.5)


def test_sem_regime_repete_a_formula_atual():
    r = bdi.calcular(**BASE)
    esperado = ((1 + 0.0607) * 1.0123 * 1.074 / (1 - 0.0615) - 1) * 100
    assert r.bdi == round(esperado, 2)
    assert r.tributos == 6.15
    assert r.regime == "atual"
    assert r.formula == bdi.FORMULA_ATUAL


def test_competencia_ate_fevereiro_de_2027_fica_no_regime_atual():
    atual = bdi.calcular(**BASE)
    fev = bdi.calcular(**BASE, competencia="2027-02")
    assert fev.bdi == atual.bdi and fev.regime == "atual"
    assert any("01/03/2027" in a or "28/02/2027" in a for a in fev.avisos)


def test_competencia_marco_de_2027_usa_a_reforma():
    r = bdi.calcular(**BASE, competencia="2027-03")
    assert r.regime == "reforma"
    assert r.formula == bdi.FORMULA_REFORMA


def test_formula_da_reforma_com_redutor_da_construcao():
    r = bdi.calcular(**BASE, regime="reforma", competencia="2027-03")
    # CBS 10,4 e IBS 0,1, ambos com redução de 50 %: t = 5,2 + 0,05 = 5,25
    t = 0.0525
    esperado = ((1 + 0.0607) * 1.0123 * 1.074 * (1 + t) / (1 - 0.025) - 1) * 100
    assert r.bdi == round(esperado, 2)
    assert r.aliquotas["cbs_efetiva"] == 5.2
    assert r.aliquotas["ibs_efetiva"] == 0.05
    assert r.tributos == round(5.25 + 2.5, 2)
    assert "2027" not in r.formula


def test_redutor_de_compras_publicas_e_cumulativo():
    r = bdi.calcular(**BASE, regime="reforma", competencia="2027-06", redutor_compras_publicas=39.7)
    fator = 0.5 * (1 - 0.397)
    assert r.aliquotas["cbs_efetiva"] == bdi._milesimo(10.4 * fator)
    assert r.aliquotas["ibs_efetiva"] == bdi._milesimo(0.1 * fator)
    sem = bdi.calcular(**BASE, regime="reforma", competencia="2027-06")
    assert r.bdi < sem.bdi


def test_fornecimento_nao_recebe_o_redutor_da_construcao():
    r = bdi.calcular(**BASE, regime="reforma", competencia="2027-03", tipo_obra="fornecimento")
    assert r.aliquotas["redutor_setorial"] == 0
    assert r.aliquotas["cbs_efetiva"] == 10.4


def test_fora_de_2027_exige_cbs():
    with pytest.raises(ValueError, match="informe cbs"):
        bdi.calcular(**BASE, regime="reforma", competencia="2028-01")
    r = bdi.calcular(**BASE, regime="reforma", competencia="2028-01", cbs=10.4)
    assert r.aliquotas["ibs"] == 0.1


def test_regime_explicito_prevalece_sobre_a_competencia():
    r = bdi.calcular(**BASE, regime="atual", competencia="2027-03")
    assert r.regime == "atual"
    assert any("01/03/2027" in a for a in r.avisos)


def test_competencia_invalida_e_redutor_fora_da_faixa():
    with pytest.raises(ValueError, match="AAAA-MM"):
        bdi.calcular(**BASE, competencia="2027-13")
    with pytest.raises(ValueError, match="entre 0 e 100"):
        bdi.calcular(**BASE, regime="reforma", redutor_setorial=120)
    with pytest.raises(ValueError, match="regime"):
        bdi.calcular(**BASE, regime="iva")


def test_iss_de_100_por_cento_na_reforma():
    with pytest.raises(ValueError, match="ISS"):
        bdi.calcular(ac=4, sg=0.8, r=1.27, df=1.23, lucro=7.4, iss=100, regime="reforma")


def test_servidor_diz_o_regime_e_a_formula():
    atual = servidor.calcular_bdi(4, 0.8, 1.27, 1.23, 7.4, iss=2.5)
    assert "Regime: atual" in atual and "1 − I" in atual
    reforma = servidor.calcular_bdi(4, 0.8, 1.27, 1.23, 7.4, iss=2.5, competencia="2027-03")
    assert "Regime: reforma" in reforma and "t_IBS/CBS" in reforma
    assert "BDI =" in reforma
