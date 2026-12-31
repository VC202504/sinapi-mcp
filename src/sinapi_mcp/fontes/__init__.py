"""Leitores das fontes oficiais. Cada módulo baixa o arquivo público do órgão e devolve os itens."""

from __future__ import annotations

import datetime as dt
import http.client
import re
import ssl
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from ..modelo import AGENTE, ErroFonte

LIMITE_DOWNLOAD = 80 * 1024 * 1024
DOMINIOS = {
    "www.caixa.gov.br", "caixa.gov.br",
    "www.gov.br", "gov.br",
    "orse.cehop.se.gov.br",
    "sin.seinfra.ce.gov.br",
}


def normalizar_competencia(valor: str) -> str:
    """Aceita AAAA-MM ou MM/AAAA. Recusa mês fora de 01–12. Versão da SEINFRA (028) fica como está."""
    t = (valor or "").strip()
    m = re.fullmatch(r"(\d{2})/(\d{4})", t)
    if m:
        t = f"{m.group(2)}-{m.group(1)}"
    if re.fullmatch(r"\d{3}(?:\.\d+)?", t):
        return t
    m = re.fullmatch(r"(\d{4})-(\d{2})", t)
    if not m or not 1 <= int(m.group(2)) <= 12:
        raise ErroFonte(f"competência inválida: {valor} (use AAAA-MM ou MM/AAAA)")
    return t


def pedido(url: str, metodo: str = "GET", dados: bytes | None = None, cabecalhos: dict | None = None) -> urllib.request.Request:
    return urllib.request.Request(url, data=dados, method=metodo, headers={"User-Agent": AGENTE, **(cabecalhos or {})})


class _Redirecionar(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        destino = urlparse(newurl)
        if destino.scheme != "https" or (destino.hostname or "") not in DOMINIOS:
            raise ErroFonte(f"redirecionamento recusado para {newurl}")
        if newurl.rstrip("/") == req.full_url.rstrip("/"):
            raise ErroFonte(f"redirecionamento em laço em {req.full_url}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def abrir(url: str, metodo: str = "GET", timeout: float = 60, inseguro: bool = False):
    if inseguro:
        raise ErroFonte("a verificação do certificado TLS não pode ser desligada")
    partes = urlparse(url)
    if partes.scheme != "https" or (partes.hostname or "") not in DOMINIOS:
        raise ErroFonte(f"endereço recusado: {url}")
    opener = urllib.request.build_opener(_Redirecionar)
    return opener.open(pedido(url, metodo), timeout=timeout)


def _falha_definitiva(exc: BaseException) -> bool:
    if isinstance(exc, urllib.error.HTTPError) and exc.code in (400, 401, 403, 404, 410):
        return True
    return False


def baixar(url: str, destino: Path, timeout: float = 900, tentativas: int = 3, inseguro: bool = False) -> Path:
    """Grava o arquivo em `destino`, tentando de novo quando o download corta no meio."""
    if inseguro:
        raise ErroFonte("a verificação do certificado TLS não pode ser desligada")
    destino.parent.mkdir(parents=True, exist_ok=True)
    ultimo: BaseException | None = None
    for k in range(tentativas):
        try:
            lido = 0
            with abrir(url, timeout=timeout) as r, open(destino, "wb") as f:
                while True:
                    bloco = r.read(1 << 20)
                    if not bloco:
                        break
                    lido += len(bloco)
                    if lido > LIMITE_DOWNLOAD:
                        raise ErroFonte(f"o download passou do tamanho máximo ({LIMITE_DOWNLOAD} bytes)")
                    f.write(bloco)
            return destino
        except ErroFonte:
            raise
        except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.IncompleteRead,
                http.client.HTTPException, OSError) as exc:
            ultimo = exc
            if _falha_definitiva(exc) or k == tentativas - 1:
                raise
            time.sleep(0.5 * (2 ** k))
    raise ErroFonte(f"o download falhou ({ultimo})")


def meses_ate(ate: str | None, quantos: int) -> list[str]:
    """Os `quantos` meses até `ate` ("2026-10"; hoje, se vazio), do mais novo para o mais antigo."""
    ref = normalizar_competencia(ate) if ate else dt.date.today().strftime("%Y-%m")
    ano, mes = (int(x) for x in ref.split("-"))
    out = []
    for _ in range(quantos):
        out.append(f"{ano}-{mes:02d}")
        mes -= 1
        if mes == 0:
            ano, mes = ano - 1, 12
    return out
