"""Leitura única de números e códigos, cabeçalho do SINAPI e relatório de importação."""

import math
from decimal import Decimal

import pytest

from sinapi_mcp import leitura
from sinapi_mcp.banco import Banco
from sinapi_mcp.fontes import orse, seinfra, sicro, sinapi
from sinapi_mcp.modelo import UFS, ErroFonte, Item
from test_basico import _xlsx


def test_numero_brasileiro_e_o_mesmo_nas_quatro_fontes():
    casos = {
        "1.234,56": Decimal("1234.56"),
        "1.234": Decimal("1234"),
        "12.34": Decimal("12.34"),
        "1234.56": Decimal("1234.56"),
        "R$ 10,00": Decimal("10.00"),
        "10,5": Decimal("10.5"),
    }
    for texto, esperado in casos.items():
        assert leitura.numero(texto) == esperado, texto
        assert sinapi.preco(texto) == float(esperado)
    assert sicro.numero_preco("12.34") == Decimal("12.34")
    assert orse.numero_preco("1.234") == Decimal("1234")
    assert seinfra.numero_preco("R$ 10,00") == Decimal("10.00")


def test_numero_invalido_nao_vira_preco():
    for ruim in ("", "abc", None, math.nan, math.inf, -math.inf, -1, 0, "0", "-3,5"):
        assert leitura.preco(ruim) is None


def test_arredonda_meio_para_cima():
    assert leitura.arredondar(Decimal("1.005"), 2) == 1.01
    assert leitura.arredondar(Decimal("1.004"), 2) == 1.00
    assert round(1.005, 2) == 1.0  # o defeito do ponto flutuante que o Decimal evita


def test_codigo_nao_corta_sufixo_e_busca_ignora_zero_a_esquerda(tmp_path):
    assert leitura.codigo("1379ABC") == ""
    assert leitura.codigo("001379") == "001379"
    assert sinapi.codigo("1379ABC") == ""
    assert sinapi.codigo(1379.0) == "1379"
    b = Banco(tmp_path / "t.db")
    b.importar("SINAPI", "PB", "sd", "2026-09", [
        Item("1379", "CIMENTO PORTLAND COMPOSTO CP II-32", "KG", 0.72, "insumo"),
    ])
    p = b.escolher_pacote("SINAPI", "PB", "sd", None)
    assert b.buscar("001379", [p])[0].codigo == "1379"
    assert b.buscar("1379ABC", [p]) == []
    b.fechar()


def test_cabecalho_sinapi_exige_as_27_ufs(tmp_path):
    cab = ["Grupo", "Código", "Descrição", "Unidade", *UFS[:20]]
    linha = ["ALVE", 103328, "ALVENARIA", "M2", *[100.0] * 20]
    arq = tmp_path / "falta.xlsx"
    _xlsx(arq, {"CSD": [["SINAPI"], cab, linha], "CCD": [["SINAPI"], cab, linha],
               "ISD": [cab, ["", 1379, "CIMENTO", "KG", *(["0,72"] * 20)]],
               "ICD": [cab, ["", 1379, "CIMENTO", "KG", *(["0,72"] * 20)]]})
    with pytest.raises(ErroFonte, match="faltam"):
        sinapi.converter(arq)


def test_relatorio_conta_lidas_descartes_e_sem_preco(tmp_path):
    cab = ["Grupo", "Código", "Descrição", "Unidade", *UFS]
    pb = UFS.index("PB")
    precos = [""] * 27
    precos[pb] = "1,005"
    linha_ok = ["ALVE", 103328, "ALVENARIA", "M2", *precos]
    precos_zero = [""] * 27
    precos_zero[pb] = 0
    linha_zero = ["ALVE", 103329, "OUTRA", "M2", *precos_zero]
    linha_ruim = ["ALVE", "103330ABC", "RUIM", "M2", *precos]
    arq = tmp_path / "ref.xlsx"
    vazio = [""] * 27
    _xlsx(arq, {
        "CSD": [["SINAPI"], cab, linha_ok, linha_zero, linha_ruim, linha_ok],
        "CCD": [["SINAPI"], cab, linha_ok],
        "ISD": [cab, ["", 1379, "CIMENTO", "KG", *vazio]],
        "ICD": [cab, ["", 1379, "CIMENTO", "KG", *vazio]],
    })
    rel = leitura.Relatorio()
    bases = sinapi.converter(arq, relatorio=rel)
    pb_itens = {i.codigo: i for i in bases[("PB", "sd")]}
    assert pb_itens["103328"].preco == 1.01
    assert rel.lidas > 0
    assert rel.descartes.get("código inválido", 0) >= 1
    assert rel.descartes.get("preço zero", 0) >= 1
    assert rel.duplicadas >= 1
    assert rel.sem_preco >= 1
    texto = rel.texto("SINAPI PB sd 2026-09")
    assert "lidas" in texto and "duplicad" in texto
