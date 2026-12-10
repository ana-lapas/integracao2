"""Vínculo manual cliente da Eskolare → contato do Conta Azul.

Corrige o contato automático (match por nome). A chave é o e-mail do pedido; o nome
só entra quando não há e-mail. O mesmo cliente aparece com nomes diferentes, e
pessoas diferentes podem ter o mesmo nome. A chave sempre sai do pedido no banco.
"""
import logging
from typing import Any

from sqlalchemy import text

from app.database import SessionLocal
from .receitas import _itens, _normalizar_chave, _request
from .settings import tabela

logger = logging.getLogger(__name__)

MAX_RESULTADOS = 10


class PagamentoNaoEncontradoError(Exception):
    """uid inexistente em eskolare_payments."""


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


def _cliente(s, payment_uid: str) -> dict:
    """Cliente do pedido deste pagamento. Sem pedido sincronizado → ValueError."""
    row = s.execute(text("""
        SELECT p.eskolare_uid, o.customer_name, o.customer_email
        FROM public.eskolare_payments p LEFT JOIN public.eskolare_orders o ON o.eskolare_uid = p.order_uid
        WHERE p.eskolare_uid = CAST(:u AS uuid)
    """), {"u": payment_uid}).mappings().first()
    if row is None:
        raise PagamentoNaoEncontradoError("Pagamento não encontrado.")
    chave = chave_cliente(row["customer_email"], row["customer_name"])
    if not chave:
        raise ValueError("O pedido deste pagamento não tem cliente identificado. Sincronize os pedidos.")
    return {"chave": chave, "customer_name": row["customer_name"], "customer_email": row["customer_email"]}


def obter_vinculo(payment_uid: str) -> dict:
    """{customer_name, customer_email, vinculo: {id, nome} | None}."""
    with SessionLocal() as s:
        cliente = _cliente(s, payment_uid)
        v = s.execute(text(f"""
            SELECT conta_azul_contato_uuid AS id, conta_azul_contato_nome AS nome
            FROM {tabela('eskolare_customer_contato_ca')} WHERE chave = :c
        """), {"c": cliente.pop("chave")}).mappings().first()
    return {**cliente, "vinculo": dict(v) if v else None}


def salvar_vinculo(payment_uid: str, contato_uuid: str, contato_nome: str) -> dict:
    """Vale para todos os pedidos do cliente. Não altera receitas já criadas no CA."""
    with SessionLocal() as s:
        chave = _cliente(s, payment_uid)["chave"]
        s.execute(text(f"""
            INSERT INTO {tabela('eskolare_customer_contato_ca')} (chave, conta_azul_contato_uuid, conta_azul_contato_nome)
            VALUES (:c, :id, :nome)
            ON CONFLICT (chave) DO UPDATE SET
                conta_azul_contato_uuid = EXCLUDED.conta_azul_contato_uuid,
                conta_azul_contato_nome = EXCLUDED.conta_azul_contato_nome, atualizado_em = NOW()
        """), {"c": chave, "id": contato_uuid, "nome": contato_nome})
        s.commit()
    logger.info("[vinculo] salvo payment=%s contato=%s", payment_uid, contato_uuid)
    return obter_vinculo(payment_uid)


def remover_vinculo(payment_uid: str) -> dict:
    """Volta ao contato automático. Idempotente."""
    with SessionLocal() as s:
        chave = _cliente(s, payment_uid)["chave"]
        s.execute(text(f"DELETE FROM {tabela('eskolare_customer_contato_ca')} WHERE chave = :c"), {"c": chave})
        s.commit()
    logger.info("[vinculo] removido payment=%s", payment_uid)
    return obter_vinculo(payment_uid)
