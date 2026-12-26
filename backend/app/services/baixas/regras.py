"""Regras da baixa (funções puras, sem I/O). Regras de negócio: services/conta_azul/__init__.py.

Unidade = batch + parcela (RN-14): o batch da Eskolare é o PAGAMENTO inteiro, e cada
transação traz o seu `installment`. Numa compra em 12x, as parcelas são sacadas em meses
diferentes, então cada uma tem o seu status e a sua baixa.
"""
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

# Precedência (RN-14): o estorno vale para a parcela inteira, mesmo que só uma transação o mostre
PRECEDENCIA = ("reverted", "withdrawn", "completed", "available")
STATUS_SACADO = frozenset({"WITHDRAWN", "COMPLETED"})   # RN-02: AVAILABLE ainda está na conta da Eskolare
ZERO = Decimal("0")
# 4xx (menos 429) é definitivo: repetir não resolve (ex.: 404 "Parcela não encontrada" = apagada no CA)
_ERRO_DEFINITIVO = re.compile(r"HTTP 4(?!29)\d\d")
_ERRO_TRANSITORIO = re.compile(r"HTTP (5\d\d|429)|timeout|timed out|incert|conex|connect|network|temporar", re.I)

StatusEnvio = Literal["PENDENTE_ENVIO", "ENVIADO", "ERRO", "IGNORADO", "VERIFICAR_MANUAL"]


class InconsistencyError(Exception):
    """Os dados da Eskolare e o que foi enviado ao CA não batem: não dar baixa, avisar."""


def erro_transitorio(msg: str | None) -> bool:
    """O erro da baixa pode sumir sozinho (5xx, 429, timeout, rede)? 4xx e erro desconhecido: não (vai à mão)."""
    if not msg or _ERRO_DEFINITIVO.search(msg):
        return False
    return bool(_ERRO_TRANSITORIO.search(msg))


def compute_batch_status(statuses: list[str]) -> str:
    """REVERTED > WITHDRAWN > COMPLETED > AVAILABLE > PENDING. Nunca olhar `cleared` (RN-14)."""
    presentes = {s.lower() for s in statuses}
    return next((s.upper() for s in PRECEDENCIA if s in presentes), "PENDING")


def compute_net_amount(gross: Decimal, commission: Decimal, anticipation: Decimal = ZERO) -> Decimal:
    """RN-02: líquido = venda − comissão − custo de antecipação. `commission-receivable` nunca entra."""
    return gross - commission - anticipation


@dataclass(frozen=True)
class ParcelaEskolare:
    """Agregado das transações de uma parcela (batch + installment)."""
    batch_status: str
    tem_chargeback: bool
    gross: Decimal
    commission: Decimal
    anticipation: Decimal
    net: Decimal
    data_liquidacao: datetime | None
    data_saque: datetime | None
    withdrawal_code: str | None


def agregar(txs: list[dict]) -> ParcelaEskolare:
    """Transações de uma parcela → valores e status. `txs`: event, status, amount, date, withdrawal_*."""
    def soma(evento: str) -> Decimal:
        return sum((Decimal(str(t["amount"])) for t in txs if t["event"] == evento), ZERO)

    vendas = [t for t in txs if t["event"] == "sale"]
    gross, commission, anticipation = soma("sale"), soma("commission-payable"), soma("anticipation-cost")
    # O saque da VENDA é o que põe o dinheiro na conta da escola
    sacada = next((t for t in vendas if t.get("withdrawal_date")), None)
    return ParcelaEskolare(
        batch_status=compute_batch_status([t["status"] for t in txs]),
        tem_chargeback=any(t["event"] == "chargeback" for t in txs),
        gross=gross, commission=commission, anticipation=anticipation,
        net=compute_net_amount(gross, commission, anticipation),
        data_liquidacao=vendas[0]["date"] if vendas else None,
        data_saque=sacada["withdrawal_date"] if sacada else None,
        withdrawal_code=sacada.get("withdrawal_code") if sacada else None,
    )


def data_pagamento(data_saque: datetime | None, data_liquidacao: datetime | None, local) -> date:
    """RN-02: data do saque; sem ela, a da liquidação. NUNCA auth_date (competência) nem due_date.

    `local`: converte para a data no fuso da escola (receitas.data_local).
    """
    quando = data_saque or data_liquidacao
    if quando is None:
        raise InconsistencyError("Parcela sacada sem data de saque nem de liquidação.")
    return local(quando)


def resolve_parcela_id(parcelas_ca: list[dict], payment_uid: str, installment: int | None) -> str:
    """Parcela do CA = entrada do MESMO pagamento com `numero == installment`.

    Só o número não basta: um pedido com 2 pagamentos tem duas parcelas "1" (RN-03).
    """
    if not installment:
        raise InconsistencyError("Transação sem número de parcela.")
    do_pagamento = [e for e in parcelas_ca if e.get("payment_uid") == payment_uid]
    achada = next((e for e in do_pagamento if e.get("numero") == installment), None)
    if achada is None or not achada.get("parcela_id"):
        raise InconsistencyError(f"Parcela {installment} não existe na entrada enviada ao Conta Azul "
                                 f"({len(do_pagamento)} parcela(s) para este pagamento).")
    return achada["parcela_id"]


def valor_da_parcela(parcelas_ca: list[dict], parcela_id: str) -> Decimal:
    entrada = next(e for e in parcelas_ca if e.get("parcela_id") == parcela_id)
    return Decimal(str(entrada["valor"]))


def should_create_baixa(batch_status: str, tem_chargeback: bool, baixa_id: str | None) -> bool:
    """RN-02: só parcela sacada, sem chargeback e ainda sem baixa."""
    return batch_status in STATUS_SACADO and not tem_chargeback and not baixa_id


@dataclass(frozen=True)
class Decisao:
    status_envio: StatusEnvio
    motivo: str | None = None
    parcela_id: str | None = None
    enfileirar: bool = False


def evaluate_transition(p: ParcelaEskolare | dict, *, baixa_id: str | None, status_atual: str,
                        payment_status: str | None, payment_envio: str | None,
                        parcelas_ca: list[dict], payment_uid: str, installment: int) -> Decisao | None:
    """O que fazer com uma parcela agora. None = manter como está (ex.: erro aguardando nova tentativa)."""
    status = p["batch_status"] if isinstance(p, dict) else p.batch_status
    chargeback = p["tem_chargeback"] if isinstance(p, dict) else p.tem_chargeback

    if baixa_id:   # RN-15: estorno depois da baixa não é desfeito automaticamente
        if status == "REVERTED" or chargeback:
            return Decisao("VERIFICAR_MANUAL", "Estornada depois da baixa: conferir no Conta Azul.")
        return Decisao("ENVIADO")
    if chargeback:
        return Decisao("VERIFICAR_MANUAL", "Chargeback: o cliente contestou a cobrança. Conferir no Conta Azul.")
    if status == "REVERTED":
        return Decisao("IGNORADO", "Estornada antes da baixa.")
    if payment_envio == "IGNORADO":
        return Decisao("IGNORADO", "Pagamento ignorado (RN-09).")
    if payment_status and payment_status != "authorized":
        return Decisao("IGNORADO", f"Pagamento {payment_status}: não há entrada para baixar.")
    if status not in STATUS_SACADO:
        return Decisao("PENDENTE_ENVIO", "Aguardando o saque para a conta da escola.")
    if any(e.get("payment_uid") is None for e in parcelas_ca):
        return Decisao("VERIFICAR_MANUAL", "Pedido enviado pelo total (RN-04): dar a baixa à mão.")
    if not any(e.get("payment_uid") == payment_uid for e in parcelas_ca):
        return Decisao("PENDENTE_ENVIO", "Aguardando a entrada ser criada no Conta Azul.")
    try:
        parcela_id = resolve_parcela_id(parcelas_ca, payment_uid, installment)
    except InconsistencyError as exc:
        return Decisao("VERIFICAR_MANUAL", str(exc))
    if status_atual == "ERRO":   # falha definitiva: só volta à fila pelo botão "Tentar de novo"
        return None
    return Decisao("PENDENTE_ENVIO", "Na fila para dar baixa.", parcela_id, enfileirar=True)


def build_baixa_payload(*, valor_parcela: Decimal, taxa: Decimal, data: date, conta_financeira: str,
                        batch_number: str, installment: int, gross: Decimal, net: Decimal) -> dict:
    """RN-02: valor_bruto = valor da parcela no CA, taxa = comissão + antecipação.

    Verificado na conta de teste (2026-12-19): assim a parcela fica QUITADA e o CA calcula o
    líquido. Com "líquido e taxa 0", a parcela fica "Recebido parcial" com a taxa em aberto.
    """
    if taxa < 0 or taxa >= valor_parcela:
        raise InconsistencyError(f"Taxa {taxa} incompatível com a parcela de {valor_parcela}.")
    return {
        "data_pagamento": data.isoformat(),
        "conta_financeira": conta_financeira,
        "metodo_pagamento": "TRANSFERENCIA_BANCARIA",
        "composicao_valor": {"valor_bruto": float(valor_parcela), "taxa": float(taxa),
                             "desconto": 0, "juros": 0, "multa": 0},
        "observacao": (f"Baixa Eskolare. Batch {batch_number}, parcela {installment}. "
                       f"Venda {gross:.2f}, taxas {taxa:.2f}, líquido {net:.2f}."),
    }
