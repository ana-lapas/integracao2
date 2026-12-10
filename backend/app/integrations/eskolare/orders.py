"""Repositório de orders: UPSERT em eskolare_orders + listagem.

Responsabilidade única: traduzir o dict da API (List Orders, full_details=true)
para SQL. Não faz HTTP.

Regras (CLAUDE.md §4 / SPEC_ORDERS.md):
- customer_uid, student_uid, student_name: NULL (a API não manda uid do customer;
  os alunos ficam em `groups[].enrollment.student`, salvo como JSONB).
- site_slug = slug do SELLER (não o subdomain do site).
- Re-sync NUNCA toca nas colunas de envio ao Conta Azul (status_envio, conta_azul_*...).
- Dados de cartão/IP são removidos de `payments` antes de salvar.
"""
import json
import logging
from datetime import date, timedelta
from typing import Any

from sqlalchemy import text

from app.database import SessionLocal
from .utils import full_name, gravar_lote, log_erro, normalizar_cpf, normalizar_email
from .utils import decimal_ou_none as _decimal, int_ou_none as _int  # nomes locais mantidos

logger = logging.getLogger("eskolare.orders")

# Colunas JSONB (serializadas com json.dumps + CAST no SQL)
_JSONB = ("groups", "payments", "seller", "billing_address", "shipping", "tags")
# Valores monetários: API manda string ("94.80") → Decimal
_MONEY = {
    "total": "order_total", "subtotal_price": "subtotal_price",
    "discount_amount": "discount_amount", "interest_amount": "interest_amount",
    "tax_amount": "tax_amount", "addition_amount": "addition_amount",
    "invoiced_amount": "invoiced_amount",
}
# Campos sensíveis de payments[] que nunca vão para o banco (nem para o front)
_PAYMENT_SENSIVEIS = {"funding_instrument": None, "customer_ip_address": None, "payment_gateway_data": {}}

_UPSERT_SQL = text("""
    INSERT INTO public.eskolare_orders (
        eskolare_uid, order_number, order_group, external_id, type, legal_entity_type,
        status, cycle, site_slug, site_uid, site_subdomain, seller,
        customer_name, customer_cpf, customer_email, customer_phone, customer_external_id,
        total, subtotal_price, discount_amount, interest_amount, tax_amount,
        addition_amount, invoiced_amount,
        date_created, date_updated, date_authorized, date_invoiced, date_delivered,
        groups, payments, billing_address, shipping, tags, is_reverted
    ) VALUES (
        :uid, :order_number, :order_group, :external_id, :type, :legal_entity_type,
        :status, :cycle, :site_slug, :site_uid, :site_subdomain, CAST(:seller AS jsonb),
        :customer_name, :customer_cpf, :customer_email, :customer_phone, :customer_external_id,
        :total, :subtotal_price, :discount_amount, :interest_amount, :tax_amount,
        :addition_amount, :invoiced_amount,
        :date_created, :date_updated, :date_authorized, :date_invoiced, :date_delivered,
        CAST(:groups AS jsonb), CAST(:payments AS jsonb), CAST(:billing_address AS jsonb),
        CAST(:shipping AS jsonb), CAST(:tags AS jsonb), :is_reverted
    )
    ON CONFLICT (eskolare_uid) DO UPDATE SET
        order_number = EXCLUDED.order_number,     order_group = EXCLUDED.order_group,
        external_id = EXCLUDED.external_id,       type = EXCLUDED.type,
        legal_entity_type = EXCLUDED.legal_entity_type,
        status = EXCLUDED.status,                 cycle = EXCLUDED.cycle,
        site_slug = EXCLUDED.site_slug,           site_uid = EXCLUDED.site_uid,
        site_subdomain = EXCLUDED.site_subdomain, seller = EXCLUDED.seller,
        customer_name = EXCLUDED.customer_name,   customer_cpf = EXCLUDED.customer_cpf,
        customer_email = EXCLUDED.customer_email, customer_phone = EXCLUDED.customer_phone,
        customer_external_id = EXCLUDED.customer_external_id,
        total = EXCLUDED.total,                   subtotal_price = EXCLUDED.subtotal_price,
        discount_amount = EXCLUDED.discount_amount, interest_amount = EXCLUDED.interest_amount,
        tax_amount = EXCLUDED.tax_amount,         addition_amount = EXCLUDED.addition_amount,
        invoiced_amount = EXCLUDED.invoiced_amount,
        date_created = EXCLUDED.date_created,     date_updated = EXCLUDED.date_updated,
        date_authorized = EXCLUDED.date_authorized, date_invoiced = EXCLUDED.date_invoiced,
        date_delivered = EXCLUDED.date_delivered,
        groups = EXCLUDED.groups,                 payments = EXCLUDED.payments,
        billing_address = EXCLUDED.billing_address, shipping = EXCLUDED.shipping,
        tags = EXCLUDED.tags,                     is_reverted = EXCLUDED.is_reverted,
        sincronizado_em = NOW(),                  updated_at = NOW()
""")


# --- conversores ---------------------------------------------------------------
def _telefone(customer: dict) -> str | None:
    """55 + DDD + número, só dígitos (ex.: "5567999990000")."""
    partes = (customer.get(k) or "" for k in ("phone_country_code", "phone_area_code", "phone_number"))
    digitos = "".join(c for c in "".join(map(str, partes)) if c.isdigit())
    return digitos or None


def sanitizar_payments(payments: list[dict] | None) -> list[dict]:
    """Remove dados de cartão (titular, dígitos, validade), IP e dados do gateway."""
    return [{**p, **_PAYMENT_SENSIVEIS} for p in (payments or []) if isinstance(p, dict)]


# --- mapper + escrita -------------------------------------------------------------
def montar_params(raw: dict[str, Any], site_slug_padrao: str | None = None) -> dict[str, Any] | None:
    """Traduz 1 order da API para os parâmetros do UPSERT.

    Retorna None se inválido (sem uid) — o erro é gravado em eskolare_log.
    """
    uid = raw.get("uid")
    if not uid:
        log_erro("order_sem_uid", "order", None, raw)
        return None

    customer = raw.get("customer") or {}
    seller = raw.get("seller") or {}
    site = raw.get("site") or {}
    params: dict[str, Any] = {
        "uid": uid,
        "order_number": raw.get("order_number"),
        "order_group": raw.get("order_group"),
        "external_id": raw.get("external_id") or None,          # "" → None
        "type": raw.get("type") or "order",
        "legal_entity_type": raw.get("legal_entity_type"),
        "status": raw.get("status"),
        "cycle": _int(raw.get("cycle")),
        "site_slug": seller.get("slug") or site_slug_padrao,   # slug do SELLER
        "site_uid": site.get("uid"),
        "site_subdomain": site.get("subdomain"),              # só display
        "customer_name": full_name(customer.get("first_name"), customer.get("last_name")),
        "customer_cpf": normalizar_cpf(customer.get("document")),
        "customer_email": normalizar_email(customer.get("email")),
        "customer_phone": _telefone(customer),
        "customer_external_id": customer.get("external_id") or None,
        "date_created": raw.get("date_created"),
        "date_updated": raw.get("date_updated"),
        "date_authorized": raw.get("date_authorized"),
        "date_invoiced": raw.get("date_invoiced"),
        "date_delivered": raw.get("date_delivered"),
        "is_reverted": bool(raw.get("is_reverted")),
    }
    params.update({col: _decimal(raw.get(campo)) for col, campo in _MONEY.items()})

    jsonb = {
        "groups": raw.get("groups") or [],                  # alunos + produtos
        "payments": sanitizar_payments(raw.get("payments")),
        "seller": seller or None,
        "billing_address": raw.get("billing_address"),
        "shipping": raw.get("shipping"),
        "tags": raw.get("tags") or [],
    }
    params.update({k: (json.dumps(v, ensure_ascii=False) if v is not None else None) for k, v in jsonb.items()})
    return params


def upsert_orders(raws: list[dict[str, Any]], site_slug_padrao: str | None = None) -> tuple[int, int]:
    """UPSERT de uma página inteira (1 transação). Retorna (inseridos, erros)."""
    validos = [p for p in (montar_params(r, site_slug_padrao) for r in raws) if p is not None]
    inseridos, erros = gravar_lote(
        _UPSERT_SQL, validos, entidade="order",
        session_factory=SessionLocal, log_erro_fn=_log_erro,
    )
    return inseridos, erros + (len(raws) - len(validos))


def upsert_order(raw: dict[str, Any], site_slug_padrao: str | None = None) -> bool:
    """UPSERT de 1 order. True se ok, False se inválido (logado em eskolare_log)."""
    params = montar_params(raw, site_slug_padrao)
    if params is None:
        return False
    with SessionLocal() as session:
        session.execute(_UPSERT_SQL, params)
        session.commit()
    return True


def _log_erro(servico: str, entidade_uid: str | None, payload: dict,
              resposta_erro: str | None = None) -> None:
    log_erro(servico, "order", entidade_uid, payload, resposta_erro)


# --- leitura ---------------------------------------------------------------------
_COLUNAS_LISTA = """
    eskolare_uid, order_number, order_group, external_id, type, legal_entity_type,
    status, cycle, site_slug, site_subdomain, seller,
    customer_name, customer_cpf, customer_email, customer_phone,
    total, subtotal_price, discount_amount, interest_amount, tax_amount,
    addition_amount, invoiced_amount,
    date_created, date_updated, date_authorized, date_invoiced, date_delivered,
    groups, payments, tags, is_reverted, status_envio, sincronizado_em,
    (SELECT COALESCE(jsonb_agg(jsonb_build_object('uid', p.eskolare_uid, 'status_envio', p.status_envio)
                               ORDER BY p.code), '[]'::jsonb)
     FROM public.eskolare_payments p
     WHERE p.order_uid = eskolare_orders.eskolare_uid AND p.status = 'authorized') AS pagamentos_envio
"""


def _escape_like(termo: str) -> str:
    return termo.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def listar_orders(
    limit: int,
    offset: int,
    status: list[str] | None = None,
    cycle: int | None = None,
    search: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> dict:
    """Lista paginada + resumo para os cards.

    Retorna {"total", "items", "resumo": {"total", "por_status", "ultima_sync"}}.
    `resumo` ignora os filtros (visão geral). SQL 100% parametrizado: só
    trechos FIXOS entram no WHERE; valores do usuário vão como parâmetros.
    """
    where, params = [], {"limit": limit, "offset": offset}
    if status:
        where.append("status = ANY(:status)"); params["status"] = list(status)
    if cycle is not None:
        where.append("cycle = :cycle"); params["cycle"] = cycle
    if search:
        where.append("(order_number ILIKE :q ESCAPE '\\' OR customer_name ILIKE :q ESCAPE '\\')")
        params["q"] = f"%{_escape_like(search.strip())}%"
    if date_from:
        where.append("date_created >= :df"); params["df"] = date_from
    if date_to:   # inclusivo: até o fim do dia
        where.append("date_created < :dt"); params["dt"] = date_to + timedelta(days=1)
    filtro = f"WHERE {' AND '.join(where)}" if where else ""

    with SessionLocal() as session:
        total = session.execute(
            text(f"SELECT COUNT(*) FROM public.eskolare_orders {filtro}"), params
        ).scalar_one()
        rows = session.execute(
            text(f"""
                SELECT {_COLUNAS_LISTA} FROM public.eskolare_orders {filtro}
                ORDER BY date_updated DESC NULLS LAST, eskolare_uid
                LIMIT :limit OFFSET :offset
            """),
            params,
        ).mappings().all()
        por_status = dict(session.execute(
            text("SELECT status, COUNT(*) FROM public.eskolare_orders GROUP BY status")
        ).all())
        ultima_sync = session.execute(
            text("SELECT MAX(sincronizado_em) FROM public.eskolare_orders")
        ).scalar_one()

    return {
        "total": total,
        "items": [dict(r) for r in rows],
        "resumo": {"total": sum(por_status.values()), "por_status": por_status, "ultima_sync": ultima_sync},
    }
