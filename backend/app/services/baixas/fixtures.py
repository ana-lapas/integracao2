"""Transações fictícias no formato da API (cenários da SPEC_ESKOLARE_TRANSACTIONS §11).

Os batch_numbers da spec não existem nesta escola: os cenários foram montados com valores
fictícios, mas com a estrutura real (batch = pagamento; `installment` em cada transação).
"""
import uuid


def tx(batch: str, installment: int, event: str, status: str, amount: str, *, payment: str = "pay-1",
       installments: int = 1, date: str = "2026-11-22T10:00:00-03:00", saque: str | None = None) -> dict:
    tipo = "credit" if event == "sale" else "debit"
    return {
        "uid": str(uuid.uuid5(uuid.NAMESPACE_OID, f"{batch}:{installment}:{event}")), "amount": amount, "date": date,
        "type": tipo, "cleared": status != "pending", "installment": installment, "event": event, "status": status,
        "batch": {"uid": str(uuid.uuid5(uuid.NAMESPACE_OID, batch)), "batch_number": batch, "payment": {
            "uid": str(uuid.uuid5(uuid.NAMESPACE_OID, payment)), "code": f"ORD-{payment}", "installments": installments,
            "funding_instrument": {"holder": "NAO GRAVAR", "first_digits": "411111", "last_digits": "1111"},
            "order": {"order_number": f"9{batch[-4:]}-01", "customer": {"document": "000"}}}},
        "withdrawal": None if not saque else {"uid": str(uuid.uuid5(uuid.NAMESPACE_OID, saque)), "code": saque,
                                              "date_completed": "2026-12-01T10:28:28-03:00",
                                              "bank_account_holder": "NAO GRAVAR", "deposit_receipt": "https://s3/assinado"},
        "date_created": "2026-11-01T10:00:00-03:00", "date_updated": "2026-12-01T10:30:00-03:00",
    }


def parcela(batch: str, inst: int, status: str, venda: str, comissao: str, *, antecipacao: str | None = None, **kw) -> list[dict]:
    """sale + commission-payable (+ anticipation-cost) de uma parcela, todos no mesmo status."""
    saque = kw.pop("saque", "WTD-1" if status == "withdrawn" else None)
    itens = [tx(batch, inst, "sale", status, venda, saque=saque, **kw), tx(batch, inst, "commission-payable", status, comissao, saque=saque, **kw)]
    if antecipacao:
        itens.append(tx(batch, inst, "anticipation-cost", status, antecipacao, saque=saque, **kw))
    return itens


# Cenários da spec
SPL_3GL99TQ = [tx("SPL-3GL99TQ", 1, e, "reverted", v) for e, v in (("sale", "100.00"), ("commission-payable", "4.50"), ("commission-receivable", "1.00"))]
SPL_64XVVSK = [tx("SPL-64XVVSK", 1, e, "pending", v) for e, v in (("sale", "100.00"), ("commission-payable", "4.50"), ("commission-receivable", "1.00"))]
SPL_5F68SE5 = [tx("SPL-5F68SE5", 6, e, "reverted", v, installments=6) for e, v in (("sale", "50.00"), ("commission-payable", "2.25"), ("commission-receivable", "0.50"))]
DISPONIVEL = parcela("SPL-DISPONIV", 1, "available", "6896.05", "551.29")
SACADO = parcela("SPL-SACADO01", 1, "withdrawn", "6896.05", "551.29")
