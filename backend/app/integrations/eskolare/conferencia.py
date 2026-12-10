"""Conferência dos responsáveis: em quais sistemas cada customer da Eskolare já existe.

Só leitura e só informativa (tela Clientes): não cria vínculo nem muda o contato
usado no envio. O sync do Conta Azul não usa este módulo.

Compara NOME normalizado (sem acento, maiúsculas, espaços); no Sophia, tenta também
o e-mail. Nunca CPF. Vale o nome do cadastro e o dos pedidos do mesmo e-mail, porque
há customers sem nome.
"""
from collections import defaultdict
from typing import Any

from sqlalchemy import text

from app.services.conta_azul.receitas import _normalizar_chave
from app.services.conta_azul.settings import tabela
from app.services.conta_azul.vinculos import chave_cliente

ORIGENS = {(True, True): "sophia_conta_azul", (True, False): "sophia",
           (False, True): "conta_azul", (False, False): "eskolare"}


def _sql_fontes() -> str:
    """Todas as fontes em 1 ida ao banco (~250 ms cada).

    'conta_azul' lê de propósito a tabela SEM tabela(): é o cadastro histórico da conta de
    produção e só o nome é usado. 'manual'/'automatico' são os contatos do ambiente atual.
    """
    return f"""
        SELECT 'pedido' AS fonte, nome, email FROM (
            SELECT DISTINCT ON (lower(trim(customer_email)), customer_name)
                   customer_name AS nome, lower(trim(customer_email)) AS email
            FROM public.eskolare_orders
            ORDER BY lower(trim(customer_email)), customer_name) o
        UNION ALL SELECT 'sophia', nome, lower(trim(email)) FROM public.student_responsible
        UNION ALL SELECT 'conta_azul', nome, NULL FROM public.conta_azul_contato
        UNION ALL SELECT 'automatico', nome, NULL FROM {tabela('conta_azul_contato')}
        UNION ALL SELECT 'manual', conta_azul_contato_nome, chave FROM {tabela('eskolare_customer_contato_ca')}
    """


def carregar_fontes(session) -> list[tuple[str, str | None, str | None]]:
    return [tuple(r) for r in session.execute(text(_sql_fontes())).all()]


def conferir(customers: list[dict[str, Any]], fontes: list[tuple[str, str | None, str | None]]) -> list[dict]:
    """Acrescenta a cada customer: nome_pedido, sophia, conta_azul, origem e contato_ca.

    - sophia: {nome, por: 'nome'|'email'} | None
    - conta_azul: {nome} | None
    - contato_ca: {nome, origem: 'manual'|'automatico'} | None (o que o envio vai usar)
    """
    por_nome: dict[str, dict[str, str]] = defaultdict(dict)     # fonte → {nome normalizado: nome}
    sophia_email: dict[str, str] = {}
    manual: dict[str, str | None] = {}
    nomes_pedido: dict[str, list[str]] = defaultdict(list)
    for fonte, nome, email in fontes:
        if fonte == "manual":
            manual[email or ""] = nome
            continue
        chave = _normalizar_chave(nome)
        if fonte == "pedido":
            if chave and email:
                nomes_pedido[email].append(nome.strip())
            continue
        if chave:
            por_nome[fonte].setdefault(chave, nome.strip())
        if fonte == "sophia" and email:
            sophia_email.setdefault(email, (nome or "").strip())

    def achar(fonte: str, chaves: list[str]) -> str | None:
        return next((por_nome[fonte][c] for c in chaves if c in por_nome[fonte]), None)

    saida = []
    for c in customers:
        email = (c.get("email") or "").strip().lower()
        do_pedido = nomes_pedido.get(email, [])
        chaves = [k for k in map(_normalizar_chave, [c.get("full_name"), *do_pedido]) if k]   # "" nunca casa

        sophia = None
        if (nome := achar("sophia", chaves)):
            sophia = {"nome": nome, "por": "nome"}
        elif email in sophia_email:
            sophia = {"nome": sophia_email[email] or None, "por": "email"}
        ca = achar("conta_azul", chaves)

        contato = None
        chave_vinculo = chave_cliente(c.get("email"), c.get("full_name"))
        if chave_vinculo in manual:
            contato = {"nome": manual[chave_vinculo], "origem": "manual"}
        elif (nome := achar("automatico", chaves)):
            contato = {"nome": nome, "origem": "automatico"}

        saida.append({**c, "nome_pedido": do_pedido[0] if do_pedido else None,
                      "sophia": sophia, "conta_azul": {"nome": ca} if ca else None,
                      "origem": ORIGENS[(sophia is not None, ca is not None)], "contato_ca": contato})
    return saida
