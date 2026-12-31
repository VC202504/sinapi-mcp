"""Origem do preço, descrição por competência, tipo na chave e revisão do pacote."""

import hashlib
import sqlite3

from sinapi_mcp import servidor
from sinapi_mcp.banco import Banco
from sinapi_mcp.modelo import Item, UFS
from sinapi_mcp.orcamento import orcar
from test_basico import _xlsx


def test_descricao_e_unidade_ficam_na_competencia(tmp_path):
    b = Banco(tmp_path / "t.db")
    b.importar("SINAPI", "PB", "sd", "2026-09", [
        Item("103328", "ALVENARIA NOVA", "M2", 104.84, "composicao"),
    ])
    b.importar("SINAPI", "PB", "sd", "2026-08", [
        Item("103328", "ALVENARIA ANTIGA", "M", 100.00, "composicao"),
    ])
    precos = {x.competencia: x for x in b.precos_do_item("SINAPI", "103328", "PB", "sd")}
    assert precos["2026-09"].descricao == "ALVENARIA NOVA" and precos["2026-09"].unidade == "M2"
    assert precos["2026-08"].descricao == "ALVENARIA ANTIGA" and precos["2026-08"].unidade == "M"
    b.fechar()


def test_mudanca_so_de_unidade_e_gravada(tmp_path):
    b = Banco(tmp_path / "t.db")
    b.importar("SINAPI", "SP", "sd", "2026-09", [Item("1379", "CIMENTO", "KG", 0.80, "insumo")])
    b.importar("SINAPI", "SP", "sd", "2026-10", [Item("1379", "CIMENTO", "SC", 40.00, "insumo")])
    por = {x.competencia: x.unidade for x in b.precos_do_item("SINAPI", "1379", "SP", "sd")}
    assert por == {"2026-10": "SC", "2026-09": "KG"}
    b.fechar()


def test_mesmo_codigo_composicao_e_insumo_nao_se_apagam(tmp_path):
    b = Banco(tmp_path / "t.db")
    b.importar("SINAPI", "RJ", "sd", "2026-09", [
        Item("999", "COMP", "M2", 10.0, "composicao"),
        Item("999", "INSUMO", "KG", 2.0, "insumo"),
    ])
    achados = {(x.tipo, x.descricao, x.preco) for x in b.precos_do_item("SINAPI", "999", "RJ", "sd")}
    assert achados == {("composicao", "COMP", 10.0), ("insumo", "INSUMO", 2.0)}
    b.fechar()


def test_reimportar_guarda_a_revisao_anterior(tmp_path):
    b = Banco(tmp_path / "t.db")
    b.importar("SINAPI", "SP", "sd", "2026-09", [Item("1379", "CIMENTO", "KG", 0.80, "insumo")])
    b.importar("SINAPI", "SP", "sd", "2026-09", [Item("1379", "CIMENTO", "KG", 0.90, "insumo")])
    assert [x.preco for x in b.precos_do_item("SINAPI", "1379", "SP", "sd")] == [0.90]
    assert b.revisoes("SINAPI", "SP", "sd", "2026-09") == [1, 2]
    assert b.preco_na_revisao("SINAPI", "1379", "SP", "sd", "2026-09", 1) == 0.80
    b.fechar()


def test_preco_guarda_origem(tmp_path):
    b = Banco(tmp_path / "t.db")
    sha = hashlib.sha256(b"planilha").hexdigest()
    b.importar("SINAPI", "PB", "sd", "2026-09", [
        Item("103328", "ALVENARIA", "M2", 104.84, "composicao", "",
             url="https://exemplo/sinapi.zip", arquivo="SINAPI_Referencia.xlsx", sha256=sha, aba="CSD", linha=12),
    ])
    x = b.precos_do_item("SINAPI", "103328", "PB", "sd", "2026-09")[0]
    assert x.sha256 == sha and x.aba == "CSD" and x.linha == 12
    assert x.arquivo == "SINAPI_Referencia.xlsx" and x.url.endswith("sinapi.zip")
    b.fechar()


def test_detalhar_e_orcar_mostram_a_origem(tmp_path, monkeypatch):
    b = Banco(tmp_path / "t.db")
    sha = "a" * 64
    b.importar("SINAPI", "PB", "sd", "2026-09", [
        Item("103328", "ALVENARIA", "M2", 104.84, "composicao", "",
             arquivo="ref.xlsx", sha256=sha, aba="CSD", linha=12),
    ])
    monkeypatch.setattr(servidor, "_banco", b)
    det = servidor.detalhar_item("103328", uf="PB")
    assert "ref.xlsx" in det and "CSD" in det and "linha 12" in det and sha[:12] in det
    orc = servidor.orcar([{"codigo": "103328", "quantidade": 2}], uf="PB")
    assert "ref.xlsx" in orc and "linha 12" in orc
    o = orcar(b, [{"codigo": "103328", "quantidade": 2}], "PB")
    assert "linha 12" in o.linhas[0].fonte
    b.fechar()


def test_migra_banco_antigo_sem_perder_preco(tmp_path):
    caminho = tmp_path / "velho.db"
    con = sqlite3.connect(caminho)
    con.executescript("""
    CREATE TABLE pacote(id INTEGER PRIMARY KEY, base TEXT, uf TEXT, regime TEXT, competencia TEXT,
        itens INTEGER, importado TEXT, UNIQUE(base, uf, regime, competencia));
    CREATE TABLE item(id INTEGER PRIMARY KEY, base TEXT, codigo TEXT, descricao TEXT, unidade TEXT,
        tipo TEXT, grupo TEXT, UNIQUE(base, codigo));
    CREATE TABLE preco(pacote INTEGER, item INTEGER, valor REAL, PRIMARY KEY(pacote, item));
    CREATE VIRTUAL TABLE item_fts USING fts5(descricao, grupo);
    INSERT INTO pacote VALUES (1, 'SINAPI', 'PB', 'sd', '2026-09', 1, '2026-09-01');
    INSERT INTO item VALUES (1, 'SINAPI', '1379', 'CIMENTO', 'KG', 'insumo', '');
    INSERT INTO preco VALUES (1, 1, 0.72);
    INSERT INTO item_fts(rowid, descricao, grupo) VALUES (1, 'CIMENTO', '');
    """)
    con.commit()
    con.close()
    b = Banco(caminho)
    p = b.escolher_pacote("SINAPI", "PB", "sd", "2026-09")
    assert p is not None
    assert b.precos_do_item("SINAPI", "1379", "PB", "sd")[0].preco == 0.72
    b.importar("SINAPI", "PB", "sd", "2026-09", [Item("1379", "CIMENTO", "KG", 0.75, "insumo")])
    assert b.precos_do_item("SINAPI", "1379", "PB", "sd")[0].preco == 0.75
    assert b.revisoes("SINAPI", "PB", "sd", "2026-09") == [1, 2]
    b.fechar()


def test_importa_planilha_sinapi_baixada_a_mao(tmp_path, monkeypatch):
    cab = ["Grupo", "Código", "Descrição", "Unidade", *UFS]
    comp = [["SINAPI"], cab, ["ALVE", 103328, "ALVENARIA 9X19X19", "M2", *[100.0 + k for k in range(27)]]]
    ins = [cab, ["", 1379, "CIMENTO CP II-32", "KG", *(["0,72"] * 27)]]
    arq = tmp_path / "SINAPI_Referencia.xlsx"
    _xlsx(arq, {"CSD": comp, "CCD": comp, "ISD": ins, "ICD": ins})
    b = Banco(tmp_path / "t.db")
    from sinapi_mcp.atualizar import importar_arquivo
    pacs = importar_arquivo(b, "SINAPI", arq, "2026-09", ufs=["PB"], minimo={})
    assert pacs and pacs[0].uf == "PB"
    x = b.precos_do_item("SINAPI", "103328", "PB", "sd", "2026-09")[0]
    assert x.preco == 100.0 + UFS.index("PB")
    assert x.arquivo == "SINAPI_Referencia.xlsx" and x.aba == "CSD" and x.linha == 3
    assert x.sha256 == hashlib.sha256(arq.read_bytes()).hexdigest()
    b.fechar()
