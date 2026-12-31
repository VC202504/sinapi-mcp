"""Orçamento rápido: itens das bases × quantidades, com BDI."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .banco import COM_REGIME, Banco
from .modelo import BASES, REGIMES, UF_FIXA, rotulo_competencia


@dataclass
class LinhaOrcamento:
    base: str
    codigo: str
    descricao: str
    unidade: str
    quantidade: float
    unitario: float
    total: float
    fonte: str


@dataclass
class Orcamento:
    linhas: list[LinhaOrcamento] = field(default_factory=list)
    sem_preco: list[str] = field(default_factory=list)
    custo_direto: float = 0.0
    bdi: float = 0.0
    total: float = 0.0
    fora: list[str] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)


def _quantidade(it: dict, cod: str) -> float | None:
    if "quantidade" not in it or it["quantidade"] is None or it["quantidade"] == "":
        return None
    try:
        qtd = float(it["quantidade"])
    except (TypeError, ValueError):
        raise ValueError(f"quantidade inválida no código {cod}") from None
    if not math.isfinite(qtd) or qtd <= 0:
        raise ValueError(f"quantidade do código {cod} deve ser um número finito maior que zero")
    return qtd


def motivo_ausencia(banco: Banco, base: str, cod: str, uf: str | None, regime: str | None,
                    competencia: str | None) -> str:
    """Por que o item não entrou: base desconhecida ou não baixada, competência ausente, código inexistente ou sem preço."""
    if base not in BASES:
        return f"{base} {cod}: base desconhecida"
    pacotes = banco.pacotes(base)
    if not pacotes:
        return f"{base} {cod}: base indisponível (nada baixado)"
    uf_base = UF_FIXA.get(base) or (uf or "").upper()
    if not uf_base:
        return f"{base} {cod}: UF não informada"
    do_recorte = [p for p in pacotes if p.uf == uf_base and (base not in COM_REGIME or p.regime == (regime or "sd"))]
    if not do_recorte:
        return f"{base} {cod}: base indisponível para {uf_base}"
    if competencia and not any(p.competencia == competencia for p in do_recorte):
        return f"{base} {cod}: competência {competencia} não baixada"
    if banco.item(base, cod) is None:
        return f"{base} {cod}: código inexistente"
    onde = competencia or do_recorte[0].competencia
    return f"{base} {cod}: sem preço em {uf_base} na competência {onde}"


def orcar(banco: Banco, itens: list[dict], uf: str | None, regime: str | None = "sd", competencia: str | None = None,
          bdi: float = 0.0, base_padrao: str = "SINAPI", outras_bases: bool = False) -> Orcamento:
    """`itens`: [{"codigo": "94965", "quantidade": 12.5, "base": "SINAPI"}]. Preço unitário sem BDI da base; o BDI
    (em %) entra sobre o custo direto total.

    Por padrão, base estadual de outra UF (ORSE/SE, SEINFRA/CE) fica fora do total quando a UF pedida é outra.
    `outras_bases=True` inclui essas linhas e avisa. Quantidade ausente não vira 1."""
    o = Orcamento(bdi=bdi)
    uf_pedida = (uf or "").upper() or None
    for it in itens:
        base = str(it.get("base") or base_padrao).upper()
        cod = str(it["codigo"]).strip().upper()
        qtd = _quantidade(it, cod)
        if qtd is None:
            o.sem_preco.append(f"{base} {cod}: quantidade não informada")
            continue
        uf_base = UF_FIXA.get(base)
        if uf_base and uf_pedida and uf_base != uf_pedida and not outras_bases:
            o.fora.append(f"{base} {cod}: base de {uf_base}, fora da UF pedida ({uf_pedida})")
            continue
        pac = banco.escolher_pacote(base, uf, regime, competencia)
        precos = banco.precos_do_item(base, cod, pac.uf, pac.regime, pac.competencia) if pac else []
        if not precos:
            o.sem_preco.append(motivo_ausencia(banco, base, cod, uf, regime, competencia))
            continue
        p = precos[0]
        total = round(qtd * p.preco, 2)
        reg = REGIMES.get(p.regime, "") if p.base in COM_REGIME else ""
        fonte = " ".join(x for x in (p.base, p.uf, rotulo_competencia(p.competencia), reg) if x)
        o.linhas.append(LinhaOrcamento(base, cod, p.descricao, p.unidade, qtd, p.preco, total, fonte))
        if uf_base and uf_pedida and uf_base != uf_pedida:
            o.avisos.append(f"{base} {cod} entrou com preço de {uf_base}, não de {uf_pedida}.")
    datas = set()
    for x in o.linhas:
        pac = banco.escolher_pacote(x.base, uf if x.base not in UF_FIXA else UF_FIXA[x.base], regime, competencia)
        if pac:
            datas.add(f"{x.base} {rotulo_competencia(pac.competencia)}")
    if len(datas) > 1:
        o.avisos.append("As linhas não estão na mesma competência: " + ", ".join(sorted(datas)) + ".")
    o.custo_direto = round(sum(x.total for x in o.linhas), 2)
    o.total = round(o.custo_direto * (1 + bdi / 100), 2)
    if o.fora:
        o.avisos.append("Há itens de outra UF fora do total. Para incluí-los, peça outras_bases.")
    return o
