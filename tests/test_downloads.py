"""Falhas de download, competência, TLS, SICRO, ORSE e atomicidade, com HTTP simulado."""

import http.client
import ssl
import urllib.error
from pathlib import Path

import pytest

from sinapi_mcp import cli
from sinapi_mcp.atualizar import atualizar
from sinapi_mcp.banco import Banco
from sinapi_mcp.fontes import meses_ate, sinapi
from sinapi_mcp.fontes import orse, seinfra, sicro
from sinapi_mcp.modelo import ErroFonte, Item, UFS
from test_basico import _xlsx


def test_competencia_invalida_e_formato_brasileiro():
    from sinapi_mcp.fontes import normalizar_competencia
    assert normalizar_competencia("09/2026") == "2026-09"
    assert normalizar_competencia("2026-09") == "2026-09"
    with pytest.raises(ErroFonte, match="competência"):
        normalizar_competencia("2026-13")
    with pytest.raises(ErroFonte, match="competência"):
        meses_ate("2026-13", 1)


def test_sinapi_distingue_rede_bloqueio_e_competencia_ausente(monkeypatch):
    def rede(*_a, **_k):
        raise urllib.error.URLError("timed out")

    def laco(*_a, **_k):
        raise urllib.error.HTTPError(sinapi.url("2026-09"), 302, "Found", {}, None)

    class Resp:
        status = 404
        headers = {"Content-Type": "text/html"}
        def __enter__(self):
            return self
        def __exit__(self, *_):
            return False

    monkeypatch.setattr(sinapi, "abrir", rede)
    with pytest.raises(ErroFonte, match="rede"):
        sinapi.existe("2026-09")
    monkeypatch.setattr(sinapi, "abrir", laco)
    with pytest.raises(ErroFonte, match="redirecion"):
        sinapi.existe("2026-09")
    monkeypatch.setattr(sinapi, "abrir", lambda *_a, **_k: Resp())
    assert sinapi.existe("2026-09") is False


def test_download_repete_corte_com_espera_e_limita_tamanho(tmp_path, monkeypatch):
    from sinapi_mcp import fontes
    esperas = []
    monkeypatch.setattr(fontes.time, "sleep", lambda s: esperas.append(s))
    chamadas = {"n": 0}

    class Resp:
        def __init__(self, dados):
            self._dados = dados
            self.headers = {}
        def read(self, n=-1):
            if not self._dados:
                return b""
            if n < 0:
                out, self._dados = self._dados, b""
                return out
            out, self._dados = self._dados[:n], self._dados[n:]
            return out
        def __enter__(self):
            return self
        def __exit__(self, *_):
            return False

    def abrir_corte(*_a, **_k):
        chamadas["n"] += 1
        if chamadas["n"] < 3:
            raise http.client.IncompleteRead(b"parcial")
        return Resp(b"ok")

    monkeypatch.setattr(fontes, "abrir", abrir_corte)
    dest = tmp_path / "a.bin"
    assert fontes.baixar("https://www.caixa.gov.br/a.zip", dest).read_bytes() == b"ok"
    assert esperas and esperas[0] > 0 and esperas[-1] >= esperas[0]

    monkeypatch.setattr(fontes, "LIMITE_DOWNLOAD", 4)
    monkeypatch.setattr(fontes, "abrir", lambda *_a, **_k: Resp(b"12345"))
    with pytest.raises(ErroFonte, match="tamanho"):
        fontes.baixar("https://www.caixa.gov.br/a.zip", tmp_path / "b.bin")


def test_seinfra_nao_desliga_tls_sozinha(monkeypatch):
    def abrir_ssl(*_a, **k):
        if k.get("inseguro"):
            raise AssertionError("não deve repetir sem verificar o certificado")
        raise urllib.error.URLError(ssl.SSLError("certificate verify failed"))

    monkeypatch.setattr(seinfra, "abrir", abrir_ssl)
    with pytest.raises(ErroFonte, match="certificado"):
        seinfra.versao_no_site("sd")


def test_sicro_recusa_http_outro_dominio_e_rar():
    assert sicro.endereco_do_link("http://www.gov.br/dnit/a.7z", "https://www.gov.br/dnit/pagina") is None
    assert sicro.endereco_do_link("https://evil.example/a.7z", "https://www.gov.br/dnit/pagina") is None
    assert sicro.endereco_do_link("arquivo.rar", "https://www.gov.br/dnit/pagina") is None
    ok = sicro.endereco_do_link("/dnit/pb.7z", "https://www.gov.br/dnit/pagina")
    assert ok == "https://www.gov.br/dnit/pb.7z"


def test_seinfra_versao_pedida_diferente_e_erro(tmp_path, monkeypatch):
    b = Banco(tmp_path / "t.db")
    monkeypatch.setattr(seinfra, "versao_no_site", lambda regime: ("029", "https://sin.seinfra.ce.gov.br/x.zip", False))
    monkeypatch.setattr(seinfra, "obter", lambda *a, **k: [Item("C1", "X", "M", 1.0, "composicao")])
    with pytest.raises(ErroFonte, match="029"):
        atualizar(b, "SEINFRA", competencia="028", minimo={})
    assert b.pacotes() == []
    b.fechar()


def test_atualizacao_nao_grava_pela_metade_e_cli_falha(tmp_path, monkeypatch):
    b = Banco(tmp_path / "t.db")
    chamadas = {"n": 0}

    def obter(uf, endereco, pasta):
        chamadas["n"] += 1
        if uf == "PE":
            raise ErroFonte("corte no meio")
        return [Item("S1", "SERV", "M", 1.0, "composicao")]

    monkeypatch.setattr(sicro, "achar", lambda uf, comp: "https://www.gov.br/dnit/a.7z")
    monkeypatch.setattr(sicro, "obter", obter)
    with pytest.raises(ErroFonte, match="corte"):
        atualizar(b, "SICRO", ["PB", "PE"], "2026-07", minimo={})
    assert b.pacotes() == []
    b.fechar()

    monkeypatch.setenv("SINAPI_MCP_DADOS", str(tmp_path / "cli"))
    monkeypatch.setattr("sinapi_mcp.atualizar.atualizar", lambda *a, **k: [])
    assert cli.main(["atualizar", "SINAPI"]) == 1


def test_cabecalho_sinapi_confere_competencia(tmp_path):
    cab = ["Grupo", "Código", "Descrição", "Unidade", *UFS]
    comp = [["SINAPI 08/2026"], cab, ["ALVE", 103328, "ALVENARIA", "M2", *[10.0] * 27]]
    ins = [cab, ["", 1379, "CIMENTO", "KG", *(["1,00"] * 27)]]
    arq = tmp_path / "ref.xlsx"
    _xlsx(arq, {"CSD": comp, "CCD": comp, "ISD": ins, "ICD": ins})
    with pytest.raises(ErroFonte, match="competência"):
        sinapi.converter(arq, competencia="2026-09")
    assert sinapi.converter(arq, competencia="2026-08")[("PB", "sd")]


def test_orse_rejeita_celula_deslocada_e_pagina_incompleta():
    boa = "".join(f'<td class="CorpoTabela">{t}</td>' for t in ("00001", "SERVICO", "M2", "10,00"))
    assert orse.itens_de(f"<table><tr>{boa}</tr></table>")[0].codigo == "00001"
    ruim = "".join(f'<td class="CorpoTabela">{t}</td>' for t in ("00001", "SERVICO", "10,00"))
    with pytest.raises(ErroFonte, match="células"):
        orse.itens_de(f"<table><tr>{ruim}</tr></table>")
    with pytest.raises(ErroFonte, match="página"):
        orse.conferir_pagina("sem paginação e sem o grupo", "2026-9-1", "1", 2, 2)
