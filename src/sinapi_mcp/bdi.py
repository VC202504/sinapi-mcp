"""BDI pela fórmula do Acórdão 2622/2013 do TCU (Plenário), com as faixas de referência por tipo de obra.

    BDI = ((1 + AC + S + R + G) × (1 + DF) × (1 + L)) / (1 − I) − 1

AC = administração central, S + G = seguro e garantia, R = risco, DF = despesas financeiras, L = lucro e
I = tributos sobre o faturamento (PIS, COFINS, ISS e, na desoneração da folha, a CPRB). Todos em %.

As faixas (1º quartil, média e 3º quartil) são as da tabela do acórdão. Confira no texto oficial antes de usar em
processo: este módulo é ferramenta de apoio, não substitui a análise do orçamentista.

A partir de 01/03/2027 (comunicado conjunto RFB/CGIBS de 24/12/2026) entra o regime de transição da reforma
tributária. A fórmula segue a apresentada pelo TCU no seminário de infraestrutura de 2026:

    BDI = ((1 + AC + S + R + G) × (1 + DF) × (1 + L) × (1 + t_IBS/CBS)) / (1 − t_ISS) − 1

IBS e CBS são "por fora" (LC 214/2025, art. 12, § 2º, I) e o ISS continua "por dentro" até 2032 (art. 12, § 2º, V).
Sem `regime` nem `competencia`, o cálculo permanece o do Acórdão 2622/2013.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

# tipo de obra: {componente: (1º quartil, médio, 3º quartil)}, em %
FAIXAS_TCU: dict[str, dict[str, tuple[float, float, float]]] = {
    "edificacoes": {"AC": (3.00, 4.00, 5.50), "SG": (0.80, 0.80, 1.00), "R": (0.97, 1.27, 1.27),
                    "DF": (0.59, 1.23, 1.39), "L": (6.16, 7.40, 8.96), "BDI": (20.34, 22.12, 25.00)},
    "rodovias_ferrovias": {"AC": (3.80, 4.01, 4.67), "SG": (0.32, 0.40, 0.74), "R": (0.50, 0.56, 0.97),
                           "DF": (1.02, 1.11, 1.21), "L": (6.64, 7.30, 8.69), "BDI": (19.60, 20.97, 24.23)},
    "saneamento": {"AC": (3.43, 4.93, 6.71), "SG": (0.28, 0.49, 0.75), "R": (1.00, 1.39, 1.74),
                   "DF": (0.94, 0.99, 1.17), "L": (6.74, 8.04, 9.40), "BDI": (20.76, 24.18, 26.44)},
    "energia": {"AC": (5.29, 5.92, 7.93), "SG": (0.25, 0.51, 0.56), "R": (1.00, 1.48, 2.97),
                "DF": (1.01, 1.07, 1.11), "L": (8.00, 8.31, 9.51), "BDI": (24.00, 25.84, 27.86)},
    "portuarias": {"AC": (4.00, 5.52, 7.85), "SG": (0.81, 1.22, 1.99), "R": (1.46, 2.32, 3.16),
                   "DF": (0.94, 1.02, 1.33), "L": (7.14, 8.40, 10.43), "BDI": (22.80, 27.48, 30.95)},
    "fornecimento": {"AC": (1.50, 3.45, 4.49), "SG": (0.30, 0.48, 0.82), "R": (0.56, 0.85, 0.89),
                     "DF": (0.85, 0.85, 1.11), "L": (3.50, 5.11, 6.22), "BDI": (11.10, 14.02, 16.80)},
}
NOMES = {
    "edificacoes": "Construção de edifícios",
    "rodovias_ferrovias": "Construção de rodovias e ferrovias",
    "saneamento": "Redes de abastecimento de água, coleta de esgoto e correlatas",
    "energia": "Estações e redes de distribuição de energia elétrica",
    "portuarias": "Obras portuárias, marítimas e fluviais",
    "fornecimento": "Fornecimento de materiais e equipamentos",
}


FORMULA_ATUAL = "((1 + AC + S + R + G) × (1 + DF) × (1 + L)) / (1 − I) − 1"
FORMULA_REFORMA = "((1 + AC + S + R + G) × (1 + DF) × (1 + L) × (1 + t_IBS/CBS)) / (1 − t_ISS) − 1"

# Alíquotas de 2027 confirmadas no Ato Conjunto RFB/CGIBS nº 29/2026 e na LC 214/2025, art. 344.
# CBS: referência de 10,5 % (Resolução do Senado nº 61/2026, art. 1º) menos 0,1 p.p. (LC 214, art. 347;
# Ato Conjunto nº 29, art. 3º, § 1º). IBS: 0,05 % estadual + 0,05 % municipal.
CBS_2027 = 10.4
IBS_2027 = 0.1
# LC 214/2025, art. 261: redução de 50 % nas operações com bens imóveis, inclusive construção civil.
REDUTOR_CONSTRUCAO = 50.0
# Resolução do Senado nº 61/2026, art. 2º, e Ato Conjunto nº 29/2026, art. 6º. Só vale se informado.
REDUTOR_COMPRAS_PUBLICAS_2027 = 39.7

_COMPETENCIA = re.compile(r"^(\d{4})-(\d{2})$")


@dataclass
class ResultadoBDI:
    bdi: float                      # %
    tributos: float                 # %
    situacao: dict[str, str]        # componente → "abaixo", "dentro" ou "acima" da faixa do TCU
    faixa_bdi: tuple[float, float, float] | None
    regime: str = "atual"
    formula: str = FORMULA_ATUAL
    avisos: list[str] = field(default_factory=list)
    aliquotas: dict[str, float] | None = None


def _competencia(valor: str) -> tuple[int, int]:
    m = _COMPETENCIA.match(valor.strip())
    if not m or not 1 <= int(m.group(2)) <= 12:
        raise ValueError("competência deve estar no formato AAAA-MM")
    return int(m.group(1)), int(m.group(2))


def _regime(regime: str | None, competencia: str | None) -> str:
    if regime is not None and regime not in ("atual", "reforma"):
        raise ValueError('regime deve ser "atual" ou "reforma"')
    if competencia is None:
        return regime or "atual"
    ano, mes = _competencia(competencia)
    inferido = "reforma" if (ano, mes) >= (2027, 3) else "atual"
    if regime is None:
        return inferido
    return regime


def _redutor(nome: str, valor: float) -> float:
    if not math.isfinite(valor) or valor < 0 or valor > 100:
        raise ValueError(f"{nome} deve estar entre 0 e 100 %")
    return valor


def _milesimo(v: float) -> float:
    """Ato Conjunto RFB/CGIBS nº 29/2026, art. 7º: alíquota reduzida no milésimo de ponto percentual mais próximo."""
    return math.floor(v * 1000 + 0.5) / 1000


def _situacao(tipo_obra: str | None, valores: dict[str, float], bdi: float):
    faixas = FAIXAS_TCU.get(tipo_obra or "")
    situacao: dict[str, str] = {}
    if faixas:
        for nome, valor in (("AC", valores["ac"]), ("SG", valores["sg"]), ("R", valores["r"]),
                            ("DF", valores["df"]), ("L", valores["lucro"]), ("BDI", bdi)):
            q1, _med, q3 = faixas[nome]
            situacao[nome] = "abaixo" if valor < q1 - 1e-9 else "acima" if valor > q3 + 1e-9 else "dentro"
    return situacao, faixas["BDI"] if faixas else None


def calcular(ac: float, sg: float, r: float, df: float, lucro: float, pis: float = 0.65, cofins: float = 3.00,
             iss: float = 0.0, cprb: float = 0.0, tipo_obra: str | None = "edificacoes",
             regime: str | None = None, competencia: str | None = None, cbs: float | None = None,
             ibs: float | None = None, redutor_setorial: float | None = None,
             redutor_compras_publicas: float = 0.0) -> ResultadoBDI:
    """BDI em % a partir dos componentes em %. `iss` é a alíquota efetiva sobre o faturamento (alíquota do município
    × parcela tributável); `cprb` só entra no regime desonerado (4,5 % na construção).

    `regime` ("atual" ou "reforma") ou `competencia` ("AAAA-MM") escolhem a fórmula. Sem os dois, vale o regime
    atual. Na reforma, `cbs` e `ibs` são as alíquotas antes dos redutores; em 2027 os padrões são 10,4 % e 0,1 %.
    `redutor_setorial` padrão: 50 % na construção (LC 214/2025, art. 261) e 0 no fornecimento. O redutor de compras
    públicas padrão é 0: em 2027 o valor oficial é 39,7 %, com as exceções do art. 472 da LC 214/2025."""
    escolhido = _regime(regime, competencia)
    if escolhido == "atual":
        return _calcular_atual(ac, sg, r, df, lucro, pis, cofins, iss, cprb, tipo_obra, competencia)
    return _calcular_reforma(ac, sg, r, df, lucro, pis, cofins, iss, cprb, tipo_obra, competencia,
                             cbs, ibs, redutor_setorial, redutor_compras_publicas)


def _calcular_atual(ac, sg, r, df, lucro, pis, cofins, iss, cprb, tipo_obra, competencia) -> ResultadoBDI:
    tributos = pis + cofins + iss + cprb
    if tributos >= 100:
        raise ValueError("os tributos somam 100 % ou mais")
    bdi = ((1 + (ac + sg + r) / 100) * (1 + df / 100) * (1 + lucro / 100) / (1 - tributos / 100) - 1) * 100
    situacao, faixa = _situacao(tipo_obra, {"ac": ac, "sg": sg, "r": r, "df": df, "lucro": lucro}, bdi)
    avisos: list[str] = []
    if competencia:
        ano, mes = _competencia(competencia)
        if (ano, mes) >= (2027, 3):
            avisos.append("A competência pede o regime atual, mas a cobrança de CBS e IBS começa em 01/03/2027 "
                          "(comunicado conjunto RFB/CGIBS de 24/12/2026).")
        elif (ano, mes) >= (2027, 1):
            avisos.append("Até 28/02/2027 seguem PIS/Cofins; o destaque de CBS e IBS nos documentos fiscais ainda "
                          "é teste, sem cobrança (comunicado conjunto RFB/CGIBS de 24/12/2026).")
    return ResultadoBDI(round(bdi, 2), round(tributos, 2), situacao, faixa, "atual", FORMULA_ATUAL, avisos)


def _calcular_reforma(ac, sg, r, df, lucro, pis, cofins, iss, cprb, tipo_obra, competencia,
                      cbs, ibs, redutor_setorial, redutor_compras_publicas) -> ResultadoBDI:
    ano = mes = None
    if competencia:
        ano, mes = _competencia(competencia)
    if ibs is None:
        if ano in (2027, 2028) or competencia is None:
            ibs = IBS_2027  # LC 214/2025, art. 344: 0,05 % + 0,05 % em 2027 e 2028
        else:
            raise ValueError("informe ibs: a alíquota padrão confirmada vale para 2027 e 2028")
    if cbs is None:
        if ano == 2027 or competencia is None:
            cbs = CBS_2027
        else:
            raise ValueError("informe cbs: a alíquota padrão confirmada vale para 2027")
    if cbs < 0 or ibs < 0 or not math.isfinite(cbs) or not math.isfinite(ibs):
        raise ValueError("cbs e ibs devem ser percentuais finitos e não negativos")
    if redutor_setorial is None:
        redutor_setorial = 0.0 if tipo_obra == "fornecimento" else REDUTOR_CONSTRUCAO
    redutor_setorial = _redutor("redutor setorial", redutor_setorial)
    redutor_compras_publicas = _redutor("redutor de compras públicas", redutor_compras_publicas)
    # Ato Conjunto nº 29/2026, art. 3º, § 2º, III: a redução de 0,1 p.p. já está na CBS de 10,4 %.
    # O art. 6º, § 2º, manda aplicar o redutor de compras públicas junto com o regime diferenciado.
    fator = (1 - redutor_setorial / 100) * (1 - redutor_compras_publicas / 100)
    cbs_ef = _milesimo(cbs * fator)
    ibs_ef = _milesimo(ibs * fator)
    t = cbs_ef + ibs_ef
    if iss >= 100:
        raise ValueError("o ISS soma 100 % ou mais")
    bdi = ((1 + (ac + sg + r) / 100) * (1 + df / 100) * (1 + lucro / 100) * (1 + t / 100) / (1 - iss / 100) - 1) * 100
    situacao, faixa = _situacao(tipo_obra, {"ac": ac, "sg": sg, "r": r, "df": df, "lucro": lucro}, bdi)
    avisos = [
        "Regime de transição: IBS e CBS por fora, ISS por dentro (apresentação do TCU, seminário de infraestrutura "
        "de 2026). PIS, Cofins e CPRB não entram nesta fórmula.",
        "As faixas do Acórdão 2622/2013 foram calibradas no regime anterior; a comparação é só indicativa.",
    ]
    if competencia and (ano, mes) < (2027, 3):
        avisos.append("A cobrança de CBS e IBS começa em 01/03/2027; até 28/02/2027 o destaque é teste "
                      "(comunicado conjunto RFB/CGIBS de 24/12/2026).")
    if ano is not None and ano >= 2033 and iss:
        avisos.append("A LC 214/2025, art. 12, § 2º, V, mantém o ISS fora da base do IBS/CBS até 31/12/2032. "
                      "A partir de 2033 confira se o ISS ainda entra no denominador.")
    if ano == 2027 and redutor_compras_publicas == 0:
        oficial = f"{REDUTOR_COMPRAS_PUBLICAS_2027:.1f}".replace(".", ",")
        avisos.append(f"Redutor de compras públicas não informado (0 %). Em 2027 o percentual oficial é "
                      f"{oficial} % (Resolução do Senado nº 61/2026, art. 2º; "
                      "Ato Conjunto nº 29/2026, art. 6º), com as exceções do art. 472 da LC 214/2025.")
    if pis != 0.65 or cofins != 3.00 or cprb:
        avisos.append("PIS, Cofins e CPRB informados foram ignorados no regime de reforma.")
    aliquotas = {"cbs": cbs, "ibs": ibs, "cbs_efetiva": cbs_ef, "ibs_efetiva": ibs_ef,
                 "redutor_setorial": redutor_setorial, "redutor_compras_publicas": redutor_compras_publicas,
                 "iss": iss}
    return ResultadoBDI(round(bdi, 2), round(t + iss, 2), situacao, faixa, "reforma", FORMULA_REFORMA, avisos, aliquotas)
