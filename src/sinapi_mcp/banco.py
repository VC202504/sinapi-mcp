"""Banco local (SQLite com busca de texto FTS5) com as bases importadas.

Cada importação é um "pacote": uma base, uma UF, um regime e uma competência. Reimportar guarda uma revisão nova e
mantém a anterior. A descrição e a unidade ficam no preço daquela competência. O tipo (composição ou insumo) entra
na chave do item, para o mesmo código não apagar o outro.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path

from .modelo import UF_FIXA, Item

ESQUEMA = """
CREATE TABLE IF NOT EXISTS pacote(
    id INTEGER PRIMARY KEY, base TEXT NOT NULL, uf TEXT NOT NULL, regime TEXT NOT NULL, competencia TEXT NOT NULL,
    itens INTEGER NOT NULL, importado TEXT NOT NULL, revisao INTEGER NOT NULL DEFAULT 1,
    url TEXT NOT NULL DEFAULT '', arquivo TEXT NOT NULL DEFAULT '', sha256 TEXT NOT NULL DEFAULT '',
    UNIQUE(base, uf, regime, competencia, revisao));
CREATE TABLE IF NOT EXISTS item(
    id INTEGER PRIMARY KEY, base TEXT NOT NULL, codigo TEXT NOT NULL, descricao TEXT NOT NULL, unidade TEXT,
    tipo TEXT NOT NULL DEFAULT '', grupo TEXT, UNIQUE(base, codigo, tipo));
CREATE TABLE IF NOT EXISTS preco(
    pacote INTEGER NOT NULL, item INTEGER NOT NULL, valor REAL NOT NULL,
    descricao TEXT, unidade TEXT, grupo TEXT, aba TEXT, linha INTEGER,
    PRIMARY KEY(pacote, item)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS preco_item ON preco(item);
CREATE VIRTUAL TABLE IF NOT EXISTS item_fts USING fts5(descricao, grupo, tokenize="unicode61 remove_diacritics 2");
"""

# bases que separam o regime de encargos (as outras gravam regime "")
COM_REGIME = {"SINAPI", "SEINFRA"}

_PACOTE = "id, base, uf, regime, competencia, itens, importado, revisao, url, arquivo, sha256"


def pasta_padrao() -> Path:
    if os.environ.get("SINAPI_MCP_DADOS"):
        return Path(os.environ["SINAPI_MCP_DADOS"])
    if sys.platform == "win32" and os.environ.get("LOCALAPPDATA"):
        return Path(os.environ["LOCALAPPDATA"]) / "sinapi-mcp"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "sinapi-mcp"


@dataclass
class Pacote:
    id: int
    base: str
    uf: str
    regime: str
    competencia: str
    itens: int
    importado: str
    revisao: int = 1
    url: str = ""
    arquivo: str = ""
    sha256: str = ""


@dataclass
class Linha:
    base: str
    codigo: str
    descricao: str
    unidade: str
    tipo: str
    grupo: str
    preco: float | None = None
    uf: str = ""
    regime: str = ""
    competencia: str = ""
    url: str = ""
    arquivo: str = ""
    sha256: str = ""
    aba: str = ""
    linha: int = 0


RADICAL = 6      # palavras longas viram prefixo do radical: "bombeado" acha "bombeável", "cerâmico" acha "cerâmica"


def consulta_fts(texto: str, juncao: str = " ") -> str:
    """Texto livre → consulta FTS5, cada palavra como prefixo ("concreto fck 25" → "concre"* "fck"* "25"*). Com
    `juncao` " OR ", basta uma das palavras (a ordenação por relevância põe primeiro quem tem mais)."""
    palavras = re.findall(r"\w+", texto.lower())
    return juncao.join(f'"{p[:RADICAL] if len(p) > RADICAL + 1 else p}"*' for p in palavras)


def origem(x: Linha) -> str:
    """Trecho curto com arquivo, aba, linha e o começo do SHA-256, quando houver."""
    partes = []
    if x.arquivo:
        partes.append(x.arquivo)
    if x.aba:
        partes.append(x.aba)
    if x.linha:
        partes.append(f"linha {x.linha}")
    if x.sha256:
        partes.append(x.sha256[:12])
    return ", ".join(partes)


class Banco:
    def __init__(self, caminho: str | Path | None = None):
        if caminho is None:
            caminho = pasta_padrao() / "precos.db"
        caminho = Path(caminho)
        caminho.parent.mkdir(parents=True, exist_ok=True)
        self.caminho = caminho
        self.con = sqlite3.connect(caminho, check_same_thread=False)
        self._migrar()
        self.con.executescript(ESQUEMA)

    def fechar(self) -> None:
        self.con.close()

    def _colunas(self, tabela: str) -> set[str]:
        return {r[1] for r in self.con.execute(f"PRAGMA table_info({tabela})")}

    def _migrar(self) -> None:
        """Bancos antigos ganham revisão, origem e a chave com o tipo, sem perder preço."""
        if not self._colunas("pacote"):
            return
        c = self.con
        with c:
            if "revisao" not in self._colunas("pacote"):
                c.executescript("""
                CREATE TABLE pacote_novo(
                    id INTEGER PRIMARY KEY, base TEXT NOT NULL, uf TEXT NOT NULL, regime TEXT NOT NULL,
                    competencia TEXT NOT NULL, itens INTEGER NOT NULL, importado TEXT NOT NULL,
                    revisao INTEGER NOT NULL DEFAULT 1, url TEXT NOT NULL DEFAULT '',
                    arquivo TEXT NOT NULL DEFAULT '', sha256 TEXT NOT NULL DEFAULT '',
                    UNIQUE(base, uf, regime, competencia, revisao));
                INSERT INTO pacote_novo(id, base, uf, regime, competencia, itens, importado, revisao)
                    SELECT id, base, uf, regime, competencia, itens, importado, 1 FROM pacote;
                DROP TABLE pacote;
                ALTER TABLE pacote_novo RENAME TO pacote;
                """)
            if "descricao" not in self._colunas("preco"):
                for col, tipo in (("descricao", "TEXT"), ("unidade", "TEXT"), ("grupo", "TEXT"),
                                  ("aba", "TEXT"), ("linha", "INTEGER")):
                    c.execute(f"ALTER TABLE preco ADD COLUMN {col} {tipo}")
                c.execute("""UPDATE preco SET descricao=(SELECT descricao FROM item WHERE item.id=preco.item),
                             unidade=(SELECT unidade FROM item WHERE item.id=preco.item),
                             grupo=(SELECT grupo FROM item WHERE item.id=preco.item)""")
            sql_item = c.execute("SELECT sql FROM sqlite_master WHERE name='item'").fetchone()
            if sql_item and "UNIQUE(base, codigo, tipo)" not in (sql_item[0] or "").replace(" ", ""):
                c.executescript("""
                CREATE TABLE item_novo(
                    id INTEGER PRIMARY KEY, base TEXT NOT NULL, codigo TEXT NOT NULL, descricao TEXT NOT NULL,
                    unidade TEXT, tipo TEXT NOT NULL DEFAULT '', grupo TEXT, UNIQUE(base, codigo, tipo));
                INSERT INTO item_novo(id, base, codigo, descricao, unidade, tipo, grupo)
                    SELECT id, base, codigo, descricao, unidade, COALESCE(tipo, ''), grupo FROM item;
                DROP TABLE item;
                ALTER TABLE item_novo RENAME TO item;
                """)

    # ------------------------------------------------------------------ gravação

    def importar(self, base: str, uf: str, regime: str, competencia: str, itens: list[Item]) -> Pacote:
        """Grava uma revisão nova do pacote e mantém a anterior."""
        base, uf = base.upper(), uf.upper()
        regime = regime if base in COM_REGIME else ""
        c = self.con
        with c:
            atual = c.execute("SELECT COALESCE(MAX(revisao), 0) FROM pacote WHERE base=? AND uf=? AND regime=? AND competencia=?",
                              (base, uf, regime, competencia)).fetchone()[0]
            revisao = atual + 1
            agora = dt.datetime.now().isoformat(timespec="seconds")
            amostra = itens[0] if itens else None
            url = amostra.url if amostra else ""
            arquivo = amostra.arquivo if amostra else ""
            sha = amostra.sha256 if amostra else ""
            pid = c.execute(
                "INSERT INTO pacote(base, uf, regime, competencia, itens, importado, revisao, url, arquivo, sha256) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (base, uf, regime, competencia, len(itens), agora, revisao, url, arquivo, sha)).lastrowid
            conhecidos = {(cod, tipo or ""): iid for iid, cod, tipo in
                          c.execute("SELECT id, codigo, tipo FROM item WHERE base=?", (base,))}
            precos = []
            for it in itens:
                chave = (it.codigo, it.tipo or "")
                iid = conhecidos.get(chave)
                if iid is None:
                    iid = c.execute("INSERT INTO item(base, codigo, descricao, unidade, tipo, grupo) VALUES (?,?,?,?,?,?)",
                                    (base, it.codigo, it.descricao, it.unidade, it.tipo or "", it.grupo)).lastrowid
                    c.execute("INSERT INTO item_fts(rowid, descricao, grupo) VALUES (?,?,?)",
                              (iid, it.descricao, it.grupo))
                    conhecidos[chave] = iid
                else:
                    c.execute("UPDATE item SET descricao=?, unidade=?, grupo=? WHERE id=?",
                              (it.descricao, it.unidade, it.grupo, iid))
                    c.execute("DELETE FROM item_fts WHERE rowid=?", (iid,))
                    c.execute("INSERT INTO item_fts(rowid, descricao, grupo) VALUES (?,?,?)",
                              (iid, it.descricao, it.grupo))
                precos.append((pid, iid, it.preco, it.descricao, it.unidade, it.grupo, it.aba, it.linha))
            c.executemany("INSERT OR REPLACE INTO preco(pacote, item, valor, descricao, unidade, grupo, aba, linha) "
                          "VALUES (?,?,?,?,?,?,?,?)", precos)
        return Pacote(pid, base, uf, regime, competencia, len(itens), agora, revisao, url, arquivo, sha)

    # ------------------------------------------------------------------ leitura

    def pacotes(self, base: str | None = None) -> list[Pacote]:
        sql = f"SELECT {_PACOTE} FROM pacote k WHERE revisao=(SELECT MAX(revisao) FROM pacote x WHERE " \
              "x.base=k.base AND x.uf=k.uf AND x.regime=k.regime AND x.competencia=k.competencia)"
        args: tuple = ()
        if base:
            sql += " AND base=?"
            args = (base.upper(),)
        return [Pacote(*r) for r in self.con.execute(sql + " ORDER BY base, uf, regime, competencia DESC", args)]

    def escolher_pacote(self, base: str, uf: str | None, regime: str | None, competencia: str | None) -> Pacote | None:
        """O pacote de uma base para a UF, o regime e a competência pedidos (a mais recente, se vazia)."""
        base = base.upper()
        uf = UF_FIXA.get(base) or (uf or "").upper()
        if not uf:
            return None
        reg = (regime or "sd") if base in COM_REGIME else ""
        sql = f"SELECT {_PACOTE} FROM pacote WHERE base=? AND uf=? AND regime=?"
        args: list = [base, uf, reg]
        if competencia:
            sql += " AND competencia=?"
            args.append(competencia)
        r = self.con.execute(sql + " ORDER BY competencia DESC, revisao DESC LIMIT 1", args).fetchone()
        return Pacote(*r) if r else None

    def revisoes(self, base: str, uf: str, regime: str, competencia: str) -> list[int]:
        reg = regime if base.upper() in COM_REGIME else ""
        return [r[0] for r in self.con.execute(
            "SELECT revisao FROM pacote WHERE base=? AND uf=? AND regime=? AND competencia=? ORDER BY revisao",
            (base.upper(), uf.upper(), reg, competencia))]

    def preco_na_revisao(self, base: str, codigo: str, uf: str, regime: str, competencia: str, revisao: int) -> float | None:
        reg = regime if base.upper() in COM_REGIME else ""
        r = self.con.execute(
            "SELECT p.valor FROM preco p JOIN item i ON i.id=p.item JOIN pacote k ON k.id=p.pacote "
            "WHERE i.base=? AND i.codigo=? AND k.uf=? AND k.regime=? AND k.competencia=? AND k.revisao=?",
            (base.upper(), codigo.strip().upper(), uf.upper(), reg, competencia, revisao)).fetchone()
        return r[0] if r else None

    def _linhas(self, sql: str, args) -> list[Linha]:
        return [Linha(*r) for r in self.con.execute(sql, args)]

    def buscar(self, texto: str, pacotes: list[Pacote], tipo: str | None = None, limite: int = 20) -> list[Linha]:
        """Itens dos pacotes cuja descrição (ou grupo) tem todas as palavras do texto, os mais relevantes primeiro.
        Um código exato também é achado."""
        if not pacotes:
            return []
        ids = ",".join(str(p.id) for p in pacotes)
        filtro_tipo = " AND i.tipo=?" if tipo else ""
        extra = [tipo] if tipo else []
        campos = ("i.base, i.codigo, COALESCE(p.descricao, i.descricao), COALESCE(p.unidade, i.unidade), i.tipo, "
                  "COALESCE(p.grupo, i.grupo), p.valor, k.uf, k.regime, k.competencia, k.url, k.arquivo, k.sha256, "
                  "COALESCE(p.aba, ''), COALESCE(p.linha, 0) "
                  "FROM item i JOIN preco p ON p.item=i.id JOIN pacote k ON k.id=p.pacote")
        exatos = self._linhas(f"SELECT {campos} WHERE i.codigo=? AND k.id IN ({ids}){filtro_tipo}",
                              [texto.strip().upper(), *extra])
        achados = []
        for juncao in (" ", " OR "):              # todas as palavras; se nada, as que houver
            q = consulta_fts(texto, juncao)
            if not q:
                break
            achados = self._linhas(f"SELECT {campos} JOIN item_fts f ON f.rowid=i.id WHERE item_fts MATCH ? "
                                   f"AND k.id IN ({ids}){filtro_tipo} ORDER BY bm25(item_fts, 4.0, 1.0) LIMIT ?",
                                   [q, *extra, limite])
            if achados or exatos:
                break
        vistos = {(x.base, x.codigo, x.tipo, x.uf) for x in exatos}
        return (exatos + [x for x in achados if (x.base, x.codigo, x.tipo, x.uf) not in vistos])[:limite]

    def item(self, base: str, codigo: str, tipo: str | None = None) -> Linha | None:
        sql = "SELECT base, codigo, descricao, unidade, tipo, grupo FROM item WHERE base=? AND codigo=?"
        args: list = [base.upper(), codigo.strip().upper()]
        if tipo:
            sql += " AND tipo=?"
            args.append(tipo)
        r = self.con.execute(sql + " ORDER BY tipo LIMIT 1", args).fetchone()
        return Linha(*r) if r else None

    def precos_do_item(self, base: str, codigo: str, uf: str | None = None, regime: str | None = None,
                       competencia: str | None = None) -> list[Linha]:
        """Preços da revisão atual de cada pacote, filtrando por UF, regime e competência."""
        sql = ("SELECT i.base, i.codigo, COALESCE(p.descricao, i.descricao), COALESCE(p.unidade, i.unidade), i.tipo, "
               "COALESCE(p.grupo, i.grupo), p.valor, k.uf, k.regime, k.competencia, k.url, k.arquivo, k.sha256, "
               "COALESCE(p.aba, ''), COALESCE(p.linha, 0) "
               "FROM item i JOIN preco p ON p.item=i.id JOIN pacote k ON k.id=p.pacote "
               "WHERE i.base=? AND i.codigo=? AND k.revisao=(SELECT MAX(revisao) FROM pacote x WHERE "
               "x.base=k.base AND x.uf=k.uf AND x.regime=k.regime AND x.competencia=k.competencia)")
        args: list = [base.upper(), codigo.strip().upper()]
        for campo, v in (("k.uf", uf and uf.upper()), ("k.regime", regime if base.upper() in COM_REGIME else None),
                         ("k.competencia", competencia)):
            if v:
                sql += f" AND {campo}=?"
                args.append(v)
        return self._linhas(sql + " ORDER BY k.competencia DESC, k.uf, k.regime, i.tipo", args)
