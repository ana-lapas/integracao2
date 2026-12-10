"""Repositório de customers: UPSERT em eskolare_customers.

Responsabilidade única: traduzir o dict da API para SQL. Não faz HTTP.
"""
import logging
from collections import Counter
from typing import Any

from sqlalchemy import text

from app.database import SessionLocal
from app.services.conta_azul.receitas import _normalizar_chave
from .conferencia import carregar_fontes, conferir
from .utils import (
    full_name, gravar_lote, log_erro, normalizar_cpf, normalizar_email, normalizar_phone,
)

logger = logging.getLogger("eskolare.customers")


_UPSERT_SQL = text("""
                INSERT INTO public.eskolare_customers (
                    eskolare_uid, email, first_name, last_name, full_name,
                    tax_document, phone_number, external_id, status, is_active,
                    site_uid, site_subdomain, date_created, date_updated
                ) VALUES (
                    :uid, :email, :first_name, :last_name, :full_name,
                    :tax_document, :phone_number, :external_id, :status, :is_active,
                    :site_uid, :site_subdomain, :date_created, :date_updated
                )
                ON CONFLICT (eskolare_uid) DO UPDATE SET
                    email          = EXCLUDED.email,
                    first_name     = EXCLUDED.first_name,
                    last_name      = EXCLUDED.last_name,
                    full_name      = EXCLUDED.full_name,
                    tax_document   = EXCLUDED.tax_document,
                    phone_number   = EXCLUDED.phone_number,
                    external_id    = EXCLUDED.external_id,
                    status         = EXCLUDED.status,
                    is_active      = EXCLUDED.is_active,
                    site_uid       = EXCLUDED.site_uid,
                    site_subdomain = EXCLUDED.site_subdomain,
                    date_created   = EXCLUDED.date_created,
                    date_updated   = EXCLUDED.date_updated,
                    sincronizado_em = NOW()
            """)


def montar_params(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Traduz o dict da API para os parâmetros do UPSERT (já normalizados).

    Retorna None se inválido (sem uid) — o erro é gravado em eskolare_log.
    """
    uid = raw.get("uid")
    if not uid:
        _log_erro("customer_sem_uid", None, raw)
        return None
    site = raw.get("site") or {}
    return {
        "uid": uid,
        "email": normalizar_email(raw.get("email")),
        "first_name": (raw.get("first_name") or "").strip() or None,
        "last_name": (raw.get("last_name") or "").strip() or None,
        "full_name": full_name(raw.get("first_name"), raw.get("last_name")),
        "tax_document": normalizar_cpf(raw.get("tax_document")),
        "phone_number": normalizar_phone(raw.get("phone_number")),
        "external_id": raw.get("external_id"),
        "status": raw.get("status"),
        "is_active": raw.get("is_active"),
        "site_uid": site.get("uid"),
        "site_subdomain": site.get("subdomain"),
        "date_created": raw.get("date_created"),
        "date_updated": raw.get("date_updated"),
    }


def upsert_customers(raws: list[dict[str, Any]]) -> tuple[int, int]:
    """UPSERT de uma página inteira. Retorna (inseridos, erros).

    Caminho rápido: 1 transação com executemany (o banco é remoto, ~250ms por
    round-trip; commit por linha deixava o sync em ~0,7s/customer).
    Se o lote falhar, refaz linha a linha para isolar o customer problemático
    — erro individual nunca aborta o lote.
    """
    validos = [p for p in map(montar_params, raws) if p is not None]
    inseridos, erros = gravar_lote(
        _UPSERT_SQL, validos, entidade="customer",
        session_factory=SessionLocal, log_erro_fn=_log_erro,
    )
    return inseridos, erros + (len(raws) - len(validos))


def upsert_customer(raw: dict[str, Any]) -> bool:
    """UPSERT de 1 customer. True se ok, False se inválido (logado em eskolare_log)."""
    params = montar_params(raw)
    if params is None:
        return False
    _executar_um(params)
    return True


def _executar_um(params: dict[str, Any]) -> None:
    with SessionLocal() as session:
        session.execute(_UPSERT_SQL, params)
        session.commit()


def listar_customers(limit: int, offset: int, status: str | None = None,
                     search: str | None = None, origem: str | None = None) -> dict:
    """Customers + em quais sistemas cada um existe (ver conferencia.py).

    Retorna {"total", "items", "resumo": {"total", "por_origem", "confirmados"}}. `resumo`
    ignora os filtros. Filtra e pagina em memória: a origem é calculada por nome
    normalizado (o banco não tem `unaccent`) e são só algumas centenas de linhas.
    """
    with SessionLocal() as session:
        rows = session.execute(text("""
            SELECT eskolare_uid, full_name, email, tax_document, phone_number,
                   status, is_active, sincronizado_em
            FROM public.eskolare_customers
            ORDER BY full_name NULLS LAST, eskolare_uid
        """)).mappings().all()
        fontes = carregar_fontes(session) if rows else []
    todos = conferir([dict(r) for r in rows], fontes)

    termo = _normalizar_chave(search)
    items = [c for c in todos
             if (not status or c["status"] == status) and (not origem or c["origem"] == origem)
             and (not termo or any(termo in _normalizar_chave(c[k]) for k in ("full_name", "nome_pedido", "email")))]
    return {
        "total": len(items),
        "items": items[offset:offset + limit],
        "resumo": {"total": len(todos), "por_origem": dict(Counter(c["origem"] for c in todos)),
                   "confirmados": sum(c["contato_ca"] is not None for c in todos)},
    }


def _log_erro(servico: str, entidade_uid: str | None, payload: dict,
              resposta_erro: str | None = None) -> None:
    """Grava erro em eskolare_log (delegado ao helper compartilhado de utils)."""
    log_erro(servico, "customer", entidade_uid, payload, resposta_erro)
