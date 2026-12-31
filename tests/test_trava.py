"""UF, competência, quantidade e motivo da ausência no orçamento, na busca e na comparação."""

import math

import pytest

from sinapi_mcp import servidor
from sinapi_mcp.banco import Banco
from sinapi_mcp.modelo import Item
from sinapi_mcp.orcamento import orcar


@pytest.fixture
def banco(tmp_path, monkeypatch):
    b = Banco(tmp_path / "t.db")
    b.importar("SINAPI", "PB", "sd", "2026-09", [
        Item("103328", "ALVENARIA DE VEDAÇÃO", "M2", 104.84, "composicao", "ALVE"),
        Item("1379", "CIMENTO PORTLAND COMPOSTO CP II-32", "KG", 0.72, "insumo"),
        Item("34493", "CONCRETO USINADO BOMBEAVEL, CLASSE DE RESISTENCIA C25", "M3", 580.92, "insumo"),
    ])
    b.importar("SINAPI", "PB", "cd", "2026-10", [
        Item("1379", "CIMENTO PORTLAND COMPOSTO CP II-32", "KG", 0.70, "insumo"),
    ])
    b.importar("SINAPI", "SP", "sd", "2026-09", [
        Item("1379", "CIMENTO PORTLAND COMPOSTO CP II-32", "KG", 0.80, "insumo"),
    ])
    b.importar("SEINFRA", "CE", "sd", "028", [
        Item("C0074", "ALVENARIA DE TIJOLO CERÂMICO FURADO", "M2", 116.27, "composicao"),
    ])
    b.importar("SICRO", "PB", "", "2026-07", [
        Item("S1", "TERRAPLENAGEM", "M3", 10.0, "composicao"),
    ])
    monkeypatch.setattr(servidor, "_banco", b)
    yield b
    b.fechar()


def test_orcamento_pb_nao_soma_seinfra_ce_por_padrao(banco):
    o = orcar(banco, [{"codigo": "103328", "quantidade": 10},
                      {"codigo": "C0074", "quantidade": 2, "base": "SEINFRA"}], "PB", "sd", None)
    assert [x.codigo for x in o.linhas] == ["103328"]
    assert o.custo_direto == 1048.40
    assert o.fora and "SEINFRA" in o.fora[0] and "CE" in o.fora[0]
    assert any("outra UF" in a or "SEINFRA" in a for a in o.avisos)


def test_orcamento_aceita_outra_base_estadual_quando_pedido(banco):
    o = orcar(banco, [{"codigo": "103328", "quantidade": 10},
                      {"codigo": "C0074", "quantidade": 2, "base": "SEINFRA"}], "PB", "sd", None,
              outras_bases=True)
    assert [x.codigo for x in o.linhas] == ["103328", "C0074"]
    assert o.custo_direto == 1048.40 + 232.54
    assert any("SEINFRA" in a and "CE" in a for a in o.avisos)


def test_orcamento_avisa_competencias_diferentes(banco):
    o = orcar(banco, [{"codigo": "103328", "quantidade": 1},
                      {"codigo": "S1", "quantidade": 1, "base": "SICRO"}], "PB", "sd", None)
    assert {x.codigo for x in o.linhas} == {"103328", "S1"}
    assert any("competência" in a for a in o.avisos)


@pytest.mark.parametrize("qtd", [-1, 0, math.nan, math.inf, -math.inf])
def test_orcamento_recusa_quantidade_invalida(banco, qtd):
    with pytest.raises(ValueError, match="quantidade"):
        orcar(banco, [{"codigo": "1379", "quantidade": qtd}], "PB")


def test_orcamento_quantidade_ausente_nao_vira_um(banco):
    o = orcar(banco, [{"codigo": "1379"}], "PB")
    assert o.linhas == []
    assert o.custo_direto == 0
    assert any("quantidade" in m and "1379" in m for m in o.sem_preco)


def test_motivo_da_ausencia(banco):
    casos = {
        "999999": "inexistente",
        "103328": "sem preço",
    }
    inexistente = orcar(banco, [{"codigo": "999999", "quantidade": 1}], "PB").sem_preco[0]
    assert "inexistente" in inexistente
    outra_uf = orcar(banco, [{"codigo": "103328", "quantidade": 1}], "SP").sem_preco[0]
    assert "sem preço" in outra_uf and "SP" in outra_uf
    competencia = orcar(banco, [{"codigo": "103328", "quantidade": 1}], "PB", "sd", "2025-01").sem_preco[0]
    assert "competência" in competencia and "2025-01" in competencia
    base = orcar(banco, [{"codigo": "1", "quantidade": 1, "base": "ORSE"}], "PB", outras_bases=True).sem_preco[0]
    assert "indisponível" in base or "não baixada" in base
    assert casos  # os motivos acima deixam de ser o mesmo "SINAPI código"


def test_busca_aproximada_e_sinalizada(banco):
    p = banco.escolher_pacote("SINAPI", "PB", "sd", None)
    achados = banco.buscar("concreto inexistentexyz", [p])
    assert achados and achados[0].codigo == "34493"
    assert achados[0].aproximado
    exato = banco.buscar("concreto bombeavel", [p])
    assert exato and not exato[0].aproximado
    texto = servidor.buscar_precos("concreto inexistentexyz", uf="PB")
    assert "aproximad" in texto.lower()


def test_busca_em_pb_nao_mistura_seinfra_ce(banco):
    texto = servidor.buscar_precos("alvenaria", uf="PB")
    assert "SINAPI" in texto and "103328" in texto
    assert "C0074" not in texto
    assert "outra UF" in texto
    explicito = servidor.buscar_precos("tijolo", base="SEINFRA")
    assert "SEINFRA" in explicito


def test_comparar_ufs_respeita_o_regime(banco):
    sd = servidor.comparar_ufs("1379", regime="sd")
    assert "09/2026" in sd and "sem desoneração" in sd
    assert "R$ 0,72" in sd and "R$ 0,80" in sd
    assert "não tem preço" not in sd
    cd = servidor.comparar_ufs("1379", regime="cd")
    assert "10/2026" in cd and "com desoneração" in cd
    assert "R$ 0,70" in cd


def test_servidor_orcar_mostra_aviso_e_motivo(banco):
    texto = servidor.orcar([{"codigo": "103328", "quantidade": 1},
                            {"codigo": "C0074", "quantidade": 1, "base": "SEINFRA"},
                            {"codigo": "999999", "quantidade": 1}], uf="PB")
    assert "Total com BDI" in texto
    assert "SEINFRA" in texto
    assert "inexistente" in texto
    assert "quantidade" in servidor.orcar([{"codigo": "1379", "quantidade": -1}], uf="PB")
