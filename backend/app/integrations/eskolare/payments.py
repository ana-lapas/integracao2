"""Repositório de payments: UPSERT em eskolare_payments + listagem.

Responsabilidade única: traduzir o dict da API (List Payments) para SQL. Não faz HTTP.

Regras (CLAUDE.md §4 / SPEC_PAYMENTS.md):
- `funding_instrument` (titular, dígitos e validade do cartão) e
  `customer_ip_address` NUNCA são lidos nem salvos (PCI/LGPD).
- `amount` = `total` da API; `date_paid` = `auth_date` da API. `captured_amount`
  é salvo à parte (pode ser < total em `partially-charged`).
- `order_uid` NÃO é resolvido aqui: o orquestrador faz o lookup em lote por
  página (1 query) e passa o mapa `order_number → order_uid`. Payment que chegou
  antes da order é religado por `religar_orfaos` (sync de orders e fim do de payments).
- RN-12: re-sync NUNCA toca em conta_azul_baixa_id/status_envio/tentativas_envio/mensagem_erro.
"""
import json
import logging
from datetime import date, timedelta
from typing import Any

from sqlalchemy import text

from app.database import SessionLocal
from .utils import decimal_ou_none, gravar_lote, int_ou_none, log_erro

logger = logging.getLogger("eskolare.payments")

# Colunas numéricas: API manda string ("94.80", "0.000000") → Decimal
_NUMERICOS = {
    "amount": "total",                       # amount = total (regra do SPEC)
    "subtotal": "subtotal", "addition_amount": "addition_amount",
    "discount_amount": "discount_amount", "interest_amount": "interest_amount",
    "interest_rate": "interest_rate", "monthly_interest_rate": "monthly_interest_rate",
    "late_payment_fine": "late_payment_fine", "installment_amount": "installment_amount",
    "captured_amount": "captured_amount", "refunded_amount": "refunded_amount",
}
# De payment_method só guardamos a identificação da forma/bandeira
_PAYMENT_METHOD_CAMPOS = ("code", "name", "group", "brand")

_UPSERT_SQL = text("""
    INSERT INTO public.eskolare_payments (
        eskolare_uid, order_uid, order_number, code, label, status, charge_status,
        amount, subtotal, addition_amount, discount_amount, interest_amount,
        interest_rate, monthly_interest_rate, late_payment_fine,
        installments, installment_amount, captured_amount, refunded_amount,
        date_paid, due_date, late_payment_due_date, date_created, date_updated,
        payment_method
    ) VALUES (
        :uid, :order_uid, :order_number, :code, :label, :status, :charge_status,
        :amount, :subtotal, :addition_amount, :discount_amount, :interest_amount,
        :interest_rate, :monthly_interest_rate, :late_payment_fine,
        :installments, :installment_amount, :captured_amount, :refunded_amount,
        :date_paid, :due_date, :late_payment_due_date, :date_created, :date_updated,
        CAST(:payment_method AS jsonb)
    )
    ON CONFLICT (eskolare_uid) DO UPDATE SET
        -- nunca apaga um vínculo já feito se a order não for achada desta vez
        order_uid = COALESCE(EXCLUDED.order_uid, eskolare_payments.order_uid),
        order_number = EXCLUDED.order_number,   code = EXCLUDED.code,
        label = EXCLUDED.label,                 status = EXCLUDED.status,
        charge_status = EXCLUDED.charge_status, amount = EXCLUDED.amount,
        subtotal = EXCLUDED.subtotal,           addition_amount = EXCLUDED.addition_amount,
        discount_amount = EXCLUDED.discount_amount, interest_amount = EXCLUDED.interest_amount,
        interest_rate = EXCLUDED.interest_rate, monthly_interest_rate = EXCLUDED.monthly_interest_rate,
        late_payment_fine = EXCLUDED.late_payment_fine,
        installments = EXCLUDED.installments,   installment_amount = EXCLUDED.installment_amount,
        captured_amount = EXCLUDED.captured_amount, refunded_amount = EXCLUDED.refunded_amount,
        date_paid = EXCLUDED.date_paid,         due_date = EXCLUDED.due_date,
        late_payment_due_date = EXCLUDED.late_payment_due_date,
        date_created = EXCLUDED.date_created,   date_updated = EXCLUDED.date_updated,
        payment_method = EXCLUDED.payment_method,
        sincronizado_em = NOW(),                updated_at = NOW()
""")


# --- mapper + escrita -------------------------------------------------------------
def montar_params(raw: dict[str, Any], order_uid: str | None = None) -> dict[str, Any] | None:
    """Traduz 1 payment da API para os parâmetros do UPSERT.

    Lê só os campos listados (whitelist): `funding_instrument` e
    `customer_ip_address` nunca entram. Retorna None se inválido (sem uid).
    """
    uid = raw.get("uid")
    if not uid:
        log_erro("payment_sem_uid", "payment", None, _sem_sensiveis(raw))
        return None

    metodo = raw.get("payment_method") or {}
    params: dict[str, Any] = {
        "uid": uid,
        "order_uid": order_uid,
        "order_number": raw.get("order_number") or None,
        "code": raw.get("code") or None,
        "label": raw.get("label") or None,           # "" → None (UI mostra "Pagamento")
        "status": raw.get("status"),
        "charge_status": raw.get("charge_status"),
        "installments": int_ou_none(raw.get("installments")),
        "date_paid": raw.get("auth_date"),           # date_paid = auth_date (regra do SPEC)
        "due_date": raw.get("due_date"),
        "late_payment_due_date": raw.get("late_payment_due_date"),
        "date_created": raw.get("date_created"),
        "date_updated": raw.get("date_updated"),
        "payment_method": json.dumps(
            {k: metodo.get(k) for k in _PAYMENT_METHOD_CAMPOS if k in metodo}, ensure_ascii=False
        ) if metodo else None,
    }
    params.update({col: decimal_ou_none(raw.get(campo)) for col, campo in _NUMERICOS.items()})
    return params


def upsert_payments(raws: list[dict[str, Any]], order_uids: dict[str, str] | None = None) -> tuple[int, int]:
    """UPSERT de uma página inteira (1 transação). Retorna (inseridos, erros).

    `order_uids`: mapa order_number → eskolare_orders.eskolare_uid, montado pelo
    orquestrador com 1 query por página. Ausente no mapa → order_uid NULL.
    """
    order_uids = order_uids or {}
    validos = [
        p for p in (montar_params(r, order_uids.get(r.get("order_number") or "")) for r in raws)
        if p is not None
    ]
    inseridos, erros = gravar_lote(
        _UPSERT_SQL, validos, entidade="payment",
        session_factory=SessionLocal, log_erro_fn=_log_erro,
    )
    return inseridos, erros + (len(raws) - len(validos))


def upsert_payment(raw: dict[str, Any], order_uid: str | None = None) -> bool:
    """UPSERT de 1 payment. True se ok, False se inválido (logado em eskolare_log)."""
    params = montar_params(raw, order_uid)
    if params is None:
        return False
    with SessionLocal() as session:
        session.execute(_UPSERT_SQL, params)
        session.commit()
    return True


def _sem_sensiveis(raw: dict) -> dict:
    """Cópia para log (eskolare_log.payload_enviado) sem dados de cartão/IP."""
    return {k: v for k, v in raw.items() if k not in ("funding_instrument", "customer_ip_address")}


def _log_erro(servico: str, entidade_uid: str | None, payload: dict,
              resposta_erro: str | None = None) -> None:
    log_erro(servico, "payment", entidade_uid, payload, resposta_erro)


# --- leitura ---------------------------------------------------------------------
_COLUNAS_LISTA = """
    eskolare_uid, order_uid, order_number, code, label, status, charge_status,
    amount, subtotal, addition_amount, discount_amount, interest_amount,
    interest_rate, monthly_interest_rate, late_payment_fine,
    installments, installment_amount, captured_amount, refunded_amount,
    date_paid, due_date, late_payment_due_date, date_created, date_updated,
    payment_method, status_envio, mensagem_erro, sincronizado_em,
    (SELECT o.customer_name FROM public.eskolare_orders o
     WHERE o.eskolare_uid = eskolare_payments.order_uid) AS customer_name,
    (SELECT jsonb_build_object('total', COUNT(*), 'feitas', COUNT(*) FILTER (WHERE b.status_envio = 'ENVIADO'),
                               'falhas', COUNT(*) FILTER (WHERE b.status_envio IN ('ERRO', 'VERIFICAR_MANUAL')))
     FROM public.eskolare_batches b WHERE b.payment_uid = eskolare_payments.eskolare_uid) AS baixas
"""


def _escape_like(termo: str) -> str:
    return termo.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def listar_payments(
    limit: int,
    offset: int,
    status: list[str] | None = None,
    order_number: str | None = None,
    search: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    ignorados: bool = False,
) -> dict:
    """Lista paginada + resumo para os cards. `ignorados`: False oculta, True mostra só eles.

    Retorna {"total", "items", "resumo": {"total", "por_status", "ultima_sync"}}.
    `resumo` ignora os filtros. SQL 100% parametrizado.
    """
    where = [f"status_envio IS {'NOT ' if ignorados else ''}DISTINCT FROM 'IGNORADO'"]
    params = {"limit": limit, "offset": offset}
    if status:
        where.append("status = ANY(:status)"); params["status"] = list(status)
    if order_number:
        where.append("order_number = :order_number"); params["order_number"] = order_number.strip()
    if search:
        where.append("(code ILIKE :q ESCAPE '\\' OR label ILIKE :q ESCAPE '\\' OR order_number ILIKE :q ESCAPE '\\')")
        params["q"] = f"%{_escape_like(search.strip())}%"
    if date_from:
        where.append("date_paid >= :df"); params["df"] = date_from
    if date_to:   # inclusivo: até o fim do dia
        where.append("date_paid < :dt"); params["dt"] = date_to + timedelta(days=1)
    filtro = f"WHERE {' AND '.join(where)}"

    with SessionLocal() as session:
        total = session.execute(
            text(f"SELECT COUNT(*) FROM public.eskolare_payments {filtro}"), params
        ).scalar_one()
        rows = session.execute(
            text(f"""
                SELECT {_COLUNAS_LISTA} FROM public.eskolare_payments {filtro}
                ORDER BY date_paid DESC NULLS LAST, date_updated DESC NULLS LAST, eskolare_uid
                LIMIT :limit OFFSET :offset
            """),
            params,
        ).mappings().all()
        por_status = dict(session.execute(
            text("SELECT status, COUNT(*) FROM public.eskolare_payments GROUP BY status")
        ).all())
        ultima_sync = session.execute(
            text("SELECT MAX(sincronizado_em) FROM public.eskolare_payments")
        ).scalar_one()

    return {
        "total": total,
        "items": [dict(r) for r in rows],
        "resumo": {"total": sum(por_status.values()), "por_status": por_status, "ultima_sync": ultima_sync},
    }


_SQL_RELIGAR = """
    UPDATE public.eskolare_payments p SET order_uid = o.eskolare_uid
    FROM public.eskolare_orders o
    WHERE p.order_uid IS NULL AND p.order_number = o.order_number {filtro}
"""


def religar_orfaos(order_numbers: list[str] | None = None) -> int:
    """Liga payments sem order_uid à order que chegou depois. Idempotente: só toca order_uid NULL.

    Sem isto, um payment sincronizado antes da sua order ficava órfão para sempre: o sync
    incremental não busca de novo um payment que não mudou (e o envio o recusava por
    "pedido ainda não sincronizado"). `order_numbers`: só essas orders (1 página do sync).
    """
    if order_numbers is not None and not order_numbers:
        return 0
    filtro = "AND o.order_number = ANY(:nums)" if order_numbers is not None else ""
    with SessionLocal() as s:
        n = s.execute(text(_SQL_RELIGAR.format(filtro=filtro)), {"nums": order_numbers}).rowcount
        s.commit()
    if n:
        logger.info("[payments] %d payment(s) religado(s) à order", n)
    return n
