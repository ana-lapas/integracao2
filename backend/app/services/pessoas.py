"""Comparação de pessoas (funções puras, sem I/O).

RN-07: só SUGERE. Quem decide se dois registros são a mesma pessoa é sempre o usuário.
"""
from difflib import SequenceMatcher

from app.services.conta_azul.receitas import _normalizar_chave as normalizar_nome

NOME_MIN, EMAIL_MIN = 0.80, 0.90


def so_digitos(v) -> str:
    return "".join(c for c in str(v or "") if c.isdigit())


def cpf_valido(cpf: str | None) -> bool:
    """11 dígitos + dígitos verificadores. Recusa sequências como 000..."""
    if not cpf or len(cpf) != 11 or not cpf.isdigit() or len(set(cpf)) == 1:
        return False
    return all(sum(int(cpf[i]) * (n + 1 - i) for i in range(n)) * 10 % 11 % 10 == int(cpf[n]) for n in (9, 10))


def nomes_parecidos(a: str, b: str) -> bool:
    """Mesmo primeiro nome e (um contido no outro, ou escrita muito próxima). Recebe nomes normalizados."""
    x, y = a.split(), b.split()
    if not x or not y or x[0] != y[0]:
        return False
    curto, longo = sorted((set(x), set(y)), key=len)
    return (len(curto) > 1 and curto <= longo) or SequenceMatcher(None, a, b).ratio() >= NOME_MIN


def emails_parecidos(a: str, b: str) -> bool:
    """Mesmo usuário em outro provedor, ou diferença de digitação."""
    x, y = a.split("@")[0], b.split("@")[0]
    if min(len(x), len(y)) < 5 or x[:3] != y[:3]:      # "ana@", "info@" casariam com qualquer um
        return False
    return x == y or SequenceMatcher(None, x, y).ratio() >= EMAIL_MIN


def comparar(a: dict, b: dict) -> tuple[list[str], bool]:
    """(motivos da semelhança, cpf_diferente). Registros com `chaves_nome`, `cpfs` e `emails`."""
    motivos = []
    ca, cb = set(a["cpfs"]), set(b["cpfs"])
    if ca & cb:
        motivos.append("cpf_igual")
    na, nb = set(a["chaves_nome"]), set(b["chaves_nome"])
    if na & nb:
        motivos.append("nome_igual")
    elif any(nomes_parecidos(x, y) for x in na for y in nb):
        motivos.append("nome_parecido")
    ea, eb = set(a["emails"]), set(b["emails"])
    if ea & eb:
        motivos.append("email_igual")
    elif any(emails_parecidos(x, y) for x in ea for y in eb):
        motivos.append("email_parecido")
    return motivos, bool(ca and cb and not ca & cb)
