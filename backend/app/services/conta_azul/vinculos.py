"""Vínculo manual cliente da Eskolare → contato do Conta Azul.

Corrige o contato automático (match por nome). A chave é o e-mail do pedido; o nome
só entra quando não há e-mail. O mesmo cliente aparece com nomes diferentes, e
pessoas diferentes podem ter o mesmo nome. A chave sempre sai do banco, nunca do navegador.
"""
import logging
from typing import Any, Literal

from sqlalchemy import text

from app.database import SessionLocal
from .receitas import _itens, _normalizar_chave, _request
from .settings import tabela

logger = logging.getLogger(__name__)

MAX_RESULTADOS = 10


Origem = Literal["payments", "orders", "customers"]

# De onde sai o cliente, conforme a tela. Todas devolvem customer_name/customer_email
_SQL_CLIENTE: dict[Origem, str] = {
    "payments": """SELECT o.customer_name, o.customer_email
        FROM public.eskolare_payments p LEFT JOIN public.eskolare_orders o ON o.eskolare_uid = p.order_uid
        WHERE p.eskolare_uid = CAST(:u AS uuid)""",
    "orders": "SELECT customer_name, customer_email FROM public.eskolare_orders WHERE eskolare_uid = CAST(:u AS uuid)",
    "customers": "SELECT full_name AS customer_name, email AS customer_email "
                 "FROM public.eskolare_customers WHERE eskolare_uid = CAST(:u AS uuid)",
}


class RegistroNaoEncontradoError(Exception):
    """uid inexistente na tabela da origem."""


def chave_cliente(email: str | None, nome: str | None) -> str | None:
    """E-mail em minúsculas ou, sem e-mail, nome normalizado. Nenhum dos dois → None."""
    return (email or "").strip().lower() or _normalizar_chave(nome) or None


def _mascarar_documento(doc: Any) -> str | None:
    """Só os 4 últimos dígitos: basta para distinguir homônimos."""
    numeros = "".join(c for c in str(doc or "") if c.isdigit())
    return f"•••{numeros[-4:]}" if len(numeros) >= 4 else None


def buscar_contatos_ca(termo: str) -> list[dict]:
    """Clientes do CA que casam com o termo: [{id, nome, documento, email}]."""
    resp = _request("GET", "/v1/pessoas", servico="buscar_contato",
                    params={"busca": termo.strip(), "tipo_perfil": "Cliente", "tamanho_pagina": MAX_RESULTADOS})
    return [{"id": p["id"], "nome": p.get("nome") or "(sem nome)", "email": p.get("email"),
             "documento": _mascarar_documento(p.get("documento") or p.get("cpf") or p.get("cnpj"))}
            for p in _itens(resp.json()) if p.get("id")]


def carregar_vinculos() -> dict[str, str]:
    """{chave: contato_uuid} do ambiente atual. 1 query por sync, não 1 por pedido."""
    with SessionLocal() as s:
        return dict(s.execute(text(
            f"SELECT chave, conta_azul_contato_uuid FROM {tabela('eskolare_customer_contato_ca')}")).tuples().all())


def _cliente(s, uid: str, origem: Origem) -> dict:
    """Cliente do pagamento, pedido ou cadastro. Sem e-mail nem nome → ValueError."""
    row = s.execute(text(_SQL_CLIENTE[origem]), {"u": uid}).mappings().first()
    if row is None:
        raise RegistroNaoEncontradoError("Registro não encontrado.")
    chave = chave_cliente(row["customer_email"], row["customer_name"])
    if not chave:
        raise ValueError("Cliente sem e-mail e sem nome. Sincronize os pedidos e tente de novo.")
    return {"chave": chave, "customer_name": row["customer_name"], "customer_email": row["customer_email"]}


def obter_vinculo(uid: str, origem: Origem = "payments") -> dict:
    """{customer_name, customer_email, vinculo: {id, nome} | None}."""
    with SessionLocal() as s:
        cliente = _cliente(s, uid, origem)
        v = s.execute(text(f"""
            SELECT conta_azul_contato_uuid AS id, conta_azul_contato_nome AS nome
            FROM {tabela('eskolare_customer_contato_ca')} WHERE chave = :c
        """), {"c": cliente.pop("chave")}).mappings().first()
    return {**cliente, "vinculo": dict(v) if v else None}


def salvar_vinculo(uid: str, contato_uuid: str, contato_nome: str, origem: Origem = "payments") -> dict:
    """Vale para todos os pedidos do cliente. Não altera receitas já criadas no CA."""
    with SessionLocal() as s:
        chave = _cliente(s, uid, origem)["chave"]
        s.execute(text(f"""
            INSERT INTO {tabela('eskolare_customer_contato_ca')} (chave, conta_azul_contato_uuid, conta_azul_contato_nome)
            VALUES (:c, :id, :nome)
            ON CONFLICT (chave) DO UPDATE SET
                conta_azul_contato_uuid = EXCLUDED.conta_azul_contato_uuid,
                conta_azul_contato_nome = EXCLUDED.conta_azul_contato_nome, atualizado_em = NOW()
        """), {"c": chave, "id": contato_uuid, "nome": contato_nome})
        s.commit()
    logger.info("[vinculo] salvo %s=%s contato=%s", origem, uid, contato_uuid)
    return obter_vinculo(uid, origem)


def remover_vinculo(uid: str, origem: Origem = "payments") -> dict:
    """Volta ao contato automático. Idempotente."""
    with SessionLocal() as s:
        chave = _cliente(s, uid, origem)["chave"]
        s.execute(text(f"DELETE FROM {tabela('eskolare_customer_contato_ca')} WHERE chave = :c"), {"c": chave})
        s.commit()
    logger.info("[vinculo] removido %s=%s", origem, uid)
    return obter_vinculo(uid, origem)
