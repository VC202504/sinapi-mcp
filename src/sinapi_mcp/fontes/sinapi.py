"""SINAPI (Caixa e IBGE): do pacote mensal nacional às bases por UF e regime.

Fonte: https://www.caixa.gov.br/Downloads/sinapi-relatorios-mensais/SINAPI-AAAA-MM-formato-xlsx.zip (cerca de 16 MB),
com a planilha SINAPI_Referência_AAAA_MM.xlsx: uma coluna de custo por UF nas abas CSD e CCD (composições sem e com
desoneração) e ISD e ICD (insumos). Item sem preço na UF fica de fora.
"""

from __future__ import annotations

import re
import urllib.error
import zipfile
from pathlib import Path

from .. import leitura, xlsx
from ..modelo import UFS, ErroFonte, Item
from . import abrir, baixar, meses_ate

URL = "https://www.caixa.gov.br/Downloads/sinapi-relatorios-mensais/SINAPI-{ano}-{mes:02d}-formato-xlsx.zip"
ABAS = {"sd": ("CSD", "ISD"), "cd": ("CCD", "ICD")}


def url(competencia: str) -> str:
    ano, mes = competencia.split("-")
    return URL.format(ano=int(ano), mes=int(mes))


def existe(competencia: str) -> bool:
    """A Caixa já publicou a competência? Quando não, o endereço entra num redirecionamento sem fim."""
    try:
        with abrir(url(competencia), "HEAD", timeout=40) as r:
            return r.status == 200 and "zip" in (r.headers.get("Content-Type") or "").lower()
    except (urllib.error.URLError, OSError):
        return False


def mais_recente(ate: str | None = None) -> str:
    for c in meses_ate(ate, 4):
        if existe(c):
            return c
    raise ErroFonte("nenhuma competência do SINAPI dos últimos 4 meses respondeu no site da Caixa "
                    "(o site pode estar fora do ar ou o endereço mudou)")


def planilha_de_referencia(pacote: Path, pasta: Path) -> Path:
    """Extrai do zip a planilha SINAPI_Referência (o nome vem com o acento em codificações diferentes)."""
    with zipfile.ZipFile(pacote) as z:
        alvo = next((i for i in z.infolist() if "Refer" in i.filename and i.filename.lower().endswith(".xlsx")), None)
        if alvo is None:
            raise ErroFonte("o pacote do SINAPI não trouxe a planilha SINAPI_Referência (o formato mudou?)")
        saida = pasta / "SINAPI_Referencia.xlsx"
        saida.write_bytes(z.read(alvo))
    return saida


def codigo(v) -> str:
    """O código vem como número ou como fórmula de hiperlink: =HYPERLINK("...", 104658)."""
    s = str(v or "").strip()
    if s.startswith("="):
        m = re.search(r",\s*\"?(\d+)\"?\)\s*$", s)
        return m.group(1) if m else ""
    return leitura.codigo(v)


def preco(v) -> float | None:
    """O custo vem como número ou como texto ("1.234,56", "1.234" ou "1234.56")."""
    n = leitura.preco(v)
    return float(n) if n is not None else None


def ler_aba(planilha: Path, nome: str, tipo: str, relatorio: leitura.Relatorio | None = None) -> dict[str, list[Item]]:
    """{UF: itens} de uma aba. O cabeçalho com as siglas das UFs fica nas primeiras linhas, sobre a coluna do custo."""
    # nas composições o código é uma fórmula de hiperlink (o valor guardado é zero); nos insumos, um número
    linhas = xlsx.ler(planilha, nome, formulas=tipo == "composicao")
    k = next((i for i, ln in enumerate(linhas[:15]) if sum(1 for c in ln if str(c).strip() in UFS) >= 20), None)
    if k is None:
        raise ErroFonte(f"a aba {nome} do SINAPI não tem o cabeçalho com as UFs (o formato mudou?)")
    cab = [str(c).strip() for c in linhas[k]]
    faltam = [uf for uf in UFS if uf not in cab]
    if faltam:
        raise ErroFonte(f"a aba {nome} do SINAPI não traz as 27 UFs; faltam: {', '.join(faltam)}")
    colunas = {uf: cab.index(uf) for uf in UFS}
    out: dict[str, list[Item]] = {uf: [] for uf in colunas}
    vistos: dict[str, set[str]] = {uf: set() for uf in colunas}
    for ln in linhas[k + 1:]:
        if len(ln) < 4:
            continue
        if relatorio:
            relatorio.lidas += 1
        cod = codigo(ln[1])
        if not cod:
            if relatorio:
                relatorio.descartar("código inválido")
            continue
        grupo, desc, un = str(ln[0] or "").strip(), str(ln[2] or "").strip(), str(ln[3] or "").strip()
        for uf, col in colunas.items():
            bruto = ln[col] if col < len(ln) else ""
            motivo = leitura.motivo_preco(bruto)
            if motivo:
                if relatorio:
                    relatorio.descartar(motivo)
                continue
            if cod in vistos[uf]:
                if relatorio:
                    relatorio.duplicadas += 1
                out[uf] = [x for x in out[uf] if x.codigo != cod]
            vistos[uf].add(cod)
            n = leitura.preco(bruto)
            out[uf].append(Item(cod, desc, un, leitura.arredondar(n, 2), tipo, grupo))
            if relatorio:
                relatorio.gravadas += 1
    return out


def converter(planilha: Path, relatorio: leitura.Relatorio | None = None) -> dict[tuple[str, str], list[Item]]:
    """{(UF, regime): itens} com composições e insumos."""
    out: dict[tuple[str, str], list[Item]] = {}
    for regime, (comp, ins) in ABAS.items():
        a = ler_aba(planilha, comp, "composicao", relatorio)
        b = ler_aba(planilha, ins, "insumo", relatorio)
        for uf in a:
            out[(uf, regime)] = a[uf] + b.get(uf, [])
    return out


def obter(competencia: str, pasta: Path, relatorio: leitura.Relatorio | None = None) -> dict[tuple[str, str], list[Item]]:
    """Baixa o pacote nacional da competência e devolve as bases das 27 UFs nos dois regimes."""
    pacote = baixar(url(competencia), pasta / f"sinapi-{competencia}.zip")
    return converter(planilha_de_referencia(pacote, pasta), relatorio)
