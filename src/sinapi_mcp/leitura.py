"""Leitura única de números e códigos das bases, e o relatório de uma importação."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

_MILHAR = re.compile(r"^\d{1,3}(\.\d{3})+$")
_CODIGO = re.compile(r"^[A-Z]*\d+$")


def numero(v) -> Decimal | None:
    """Número publicado: 1.234,56 e 1.234 (milhar), 12.34 e 1234.56 (ponto decimal), com ou sem R$."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, int):
        return Decimal(v)
    if isinstance(v, float):
        if not math.isfinite(v):
            return None
        return Decimal(str(v))
    t = str(v).strip().replace("R$", "").replace(" ", "")
    if not t or t.startswith("="):
        return None
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    elif _MILHAR.fullmatch(t):
        t = t.replace(".", "")
    try:
        n = Decimal(t)
    except InvalidOperation:
        return None
    return n if n.is_finite() else None


def preco(v) -> Decimal | None:
    """Preço utilizável: finito e maior que zero. Vazio, zero, negativo, nan e infinito ficam de fora."""
    n = numero(v)
    if n is None or n <= 0:
        return None
    return n


def motivo_preco(v) -> str | None:
    """None se o preço serve; senão o motivo do descarte."""
    if v is None or str(v).strip() == "":
        return "sem preço"
    n = numero(v)
    if n is None:
        return "preço inválido"
    if n == 0:
        return "preço zero"
    if n < 0:
        return "preço negativo"
    return None


def arredondar(v: Decimal | float | int, casas: int) -> float:
    q = Decimal("1").scaleb(-casas)
    return float(Decimal(str(v)).quantize(q, rounding=ROUND_HALF_UP))


def codigo(v) -> str:
    """Código inteiro. 1379.0 vira 1379; zeros à esquerda em texto ficam; 1379ABC não vira 1379."""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    s = str(v or "").strip().upper()
    if s.endswith(".0") and s[:-2].isdigit():
        s = s[:-2]
    return s if _CODIGO.fullmatch(s) else ""


def mesmo_codigo(a: str, b: str) -> bool:
    a, b = a.strip().upper(), b.strip().upper()
    if a.isdigit() and b.isdigit():
        return (a.lstrip("0") or "0") == (b.lstrip("0") or "0")
    return a == b


@dataclass
class Relatorio:
    lidas: int = 0
    descartes: dict[str, int] = field(default_factory=dict)
    duplicadas: int = 0
    sem_preco: int = 0
    gravadas: int = 0

    def descartar(self, motivo: str) -> None:
        self.descartes[motivo] = self.descartes.get(motivo, 0) + 1
        if motivo == "sem preço":
            self.sem_preco += 1

    def texto(self, rotulo: str) -> str:
        partes = [f"{rotulo}: {self.lidas} lidas, {self.gravadas} gravadas"]
        if self.descartes:
            partes.append("descartes: " + ", ".join(f"{m} {n}" for m, n in sorted(self.descartes.items())))
        if self.duplicadas:
            partes.append(f"{self.duplicadas} duplicada(s)")
        if self.sem_preco:
            partes.append(f"{self.sem_preco} sem preço")
        return "; ".join(partes) + "."
