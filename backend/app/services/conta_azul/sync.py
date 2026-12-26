"""Orquestrador Eskolare → Conta Azul (SSE). Regras de negócio (RN-xx): ver conta_azul/__init__.py.

Cada payment `authorized` de uma order elegível vira 1 conta a receber com N parcelas
EM ABERTO (N = installments) (RN-03). Order sem payment autorizado vira 1 entrada com o total (RN-04).
Ids gravados em `eskolare_orders.conta_azul_parcelas` logo após cada POST.

NUNCA dá baixa (RN-02): a plataforma desconta uma taxa por parcela, então o valor recebido difere
do lançado e a baixa é feita à mão no Conta Azul.

Envio manual: só os pagamentos/pedidos escolhidos na tela (mesmo lock e SSE).
Pagamentos IGNORADO nunca são enviados (RN-09). Pedido só gera receita se o cliente tiver
identidade confirmada (RN-07).

Lê só eskolare_orders / eskolare_payments (+ tabelas de apoio do CA).
Commit por chamada ao CA (exceção documentada à regra de lote: perder um id
retornado pelo CA = duplicar receita). Em DRY_RUN nada é gravado.
Ver SPEC_CONTA_AZUL.md.
"""
import json
import logging
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import text

from app.database import SessionLocal, engine
from app.integrations.eskolare.customer_sync import _sse
from app.integrations.eskolare.transactions import vencimentos_por_liquidacao
from app.services import identidade
from app.services.baixas import fila as fila_baixas
from . import categorias, contatos, receitas as ca
from .auth import ContaAzulAuthError, _get_valid_access_token
from .configuracoes import obter_configuracao_atual
from .settings import get_settings, tabela

logger = logging.getLogger("conta_azul.sync")

MAX_TENTATIVAS = 5                                       # só no envio geral; o manual re-tenta sempre
PROGRESSO_A_CADA = 10
LOCK_SYNC = "ca_sync"
STATUS_ORDER_ELEGIVEIS = ("invoiced", "delivered")       # RN-01: faturado ou entregue

# Estados em que o item entra no sync: pendente, ou erro com tentativas sobrando
_FILTRO_RETRY = "(status_envio = 'PENDENTE_ENVIO' OR (status_envio = 'ERRO' AND tentativas_envio < :max))"

_COLUNAS_ORDER = """eskolare_uid, order_number, customer_name, customer_cpf, customer_email, total, groups,
           date_authorized, date_created, status_envio, tentativas_envio, conta_azul_parcelas"""

# RN-01: status elegível e data de corte
SQL_ORDERS = text(f"""
    SELECT {_COLUNAS_ORDER}
    FROM public.eskolare_orders
    WHERE status IN ('invoiced', 'delivered') AND date_created >= :corte AND {_FILTRO_RETRY}
    ORDER BY date_created
""")

SQL_ORDERS_POR_UID = text(f"""
    SELECT {_COLUNAS_ORDER} FROM public.eskolare_orders
    WHERE eskolare_uid = ANY(CAST(:uids AS uuid[])) ORDER BY date_created
""")

# Situação de cada pagamento escolhido na tela (para dizer por que algum foi pulado)
SQL_SELECIONADOS = text("""
    SELECT p.eskolare_uid, p.code, p.status, p.status_envio, p.order_uid,
           o.status AS order_status, o.status_envio AS order_envio, o.date_created >= :corte AS no_corte
    FROM public.eskolare_payments p LEFT JOIN public.eskolare_orders o ON o.eskolare_uid = p.order_uid
    WHERE p.eskolare_uid = ANY(CAST(:uids AS uuid[]))
""")

# RN-04: pedido escolhido na tela que não tem payment autorizado (os demais vão pelos payments)
SQL_ORDERS_SELECIONADAS = text("""
    SELECT o.eskolare_uid, o.order_number AS code, 'authorized' AS status, o.status_envio, o.eskolare_uid AS order_uid,
           o.status AS order_status, o.status_envio AS order_envio, o.date_created >= :corte AS no_corte,
           EXISTS (SELECT 1 FROM public.eskolare_payments p
                   WHERE p.order_uid = o.eskolare_uid AND p.status = 'authorized') AS tem_payment
    FROM public.eskolare_orders o WHERE o.eskolare_uid = ANY(CAST(:uids AS uuid[]))
""")

# RN-03: só `authorized` vira receita. RN-09: inclui os IGNORADO, porque sem eles, um pedido todo ignorado pareceria "sem pagamento"
SQL_PAYMENTS_DAS_ORDERS = text("""
    SELECT eskolare_uid, order_uid, code, amount, installments, installment_amount, payment_method, date_paid,
           status_envio
    FROM public.eskolare_payments
    WHERE order_uid = ANY(CAST(:uids AS uuid[])) AND status = 'authorized'
    ORDER BY code
""")

# RN-13: pedidos com 2+ payments autorizados não ignorados e algum sem entrada (ENVIADO = entrada criada).
# Sem filtro de status da order: ela pode já estar ENVIADO quando o novo payment chega.
_FROM_ESCOLHA = """
    FROM public.eskolare_orders o
    JOIN public.eskolare_payments p ON p.order_uid = o.eskolare_uid AND p.status = 'authorized' AND p.status_envio <> 'IGNORADO'
    WHERE o.status IN ('invoiced', 'delivered') AND o.date_created >= :corte AND o.status_envio <> 'VERIFICAR_MANUAL'
      AND NOT EXISTS (SELECT 1 FROM jsonb_array_elements(o.conta_azul_parcelas) e WHERE e->>'payment_uid' IS NULL)
    GROUP BY o.eskolare_uid, o.order_number, o.customer_name, o.total, o.date_created
    HAVING COUNT(*) > 1 AND BOOL_OR(p.status_envio <> 'ENVIADO')
"""
SQL_ESCOLHAS = text(f"""
    SELECT o.eskolare_uid, o.order_number, o.customer_name, o.total,
           jsonb_agg(jsonb_build_object(
               'uid', p.eskolare_uid, 'code', p.code, 'amount', p.amount, 'installments', p.installments,
               'installment_amount', p.installment_amount, 'forma', p.payment_method->>'name', 'date_paid', p.date_paid,
               'status_envio', p.status_envio, 'mensagem_erro', p.mensagem_erro) ORDER BY p.date_paid, p.code) AS pagamentos
    {_FROM_ESCOLHA} ORDER BY o.date_created
""")

_TABELAS = {"order": "eskolare_orders", "payment": "eskolare_payments"}


class SyncEmAndamentoError(Exception):
    """Outro sync do Conta Azul está rodando (advisory lock ocupado)."""


class AmbienteDivergenteError(Exception):
    """Há envios feitos em outra conta do CA: misturar faria a nova conta pular esses pedidos."""


class PagamentoNaoEncontradoError(Exception):
    """uid inexistente em eskolare_payments."""


class AcaoInvalidaError(Exception):
    """A ação não vale para o estado atual do pagamento."""


def chave_identidade(email: str | None) -> str:
    """RN-07: a identidade confirmada é achada pelo e-mail do pedido (minúsculo, sem espaços).
    Uma regra só para o envio (_Ctx.pessoa) e para o pré-filtro do cron."""
    return (email or "").strip().lower()


@dataclass
class _Ctx:
    dry_run: bool
    ambiente: str
    conta_id: str
    categoria_padrao: str | None
    stats: dict = field(default_factory=lambda: {
        "receitas": 0, "parcelas": 0, "erros": 0, "sem_mapeamento": 0, "verificar_manual": 0,
        "aguardando_identidade": 0, "aguardando_escolha": 0})
    # Envio manual: só estes payments (e estas orders sem payment). None = sync geral
    selecionados: set[str] | None = None
    orders_avulsas: set[str] = field(default_factory=set)
    # {e-mail: pessoa} das identidades confirmadas pelo usuário
    identidades: dict[str, dict] = field(default_factory=dict)
    pulados: list[dict] = field(default_factory=list)
    # Cache só desta execução: {identidade: contato} (a mesma pessoa tem vários pedidos)
    _contatos: dict[str, str] = field(default_factory=dict)

    def pessoa(self, order: dict) -> dict | None:
        return self.identidades.get(chave_identidade(order.get("customer_email")))

    def contato(self, pessoa: dict) -> str:
        if pessoa["id"] not in self._contatos:
            self._contatos[pessoa["id"]] = contatos.resolver(pessoa)
        return self._contatos[pessoa["id"]]


# --- persistência de estado (no-op em DRY_RUN) --------------------------------------------
def _marcar(ctx: _Ctx, entidade: str, uid: Any, status: str, msg: str | None = None, delta_tentativas: int = 0) -> None:
    if ctx.dry_run:
        return
    with SessionLocal() as s:
        s.execute(text(f"""
            UPDATE public.{_TABELAS[entidade]}
            SET status_envio = :s, mensagem_erro = :m, tentativas_envio = GREATEST(tentativas_envio + :d, 0),
                conta_azul_ambiente = :amb
            WHERE eskolare_uid = :uid
        """), {"s": status, "m": msg, "d": delta_tentativas, "amb": ctx.ambiente, "uid": str(uid)})
        s.commit()


def _salvar_parcelas(ctx: _Ctx, order_uid: Any, entradas: list[dict], descricao: str, payment_uid: str | None) -> None:
    """Grava o JSONB + ids da 1ª parcela e, na mesma transação, marca o payment como ENVIADO.

    ENVIADO = entrada criada em aberto, não "recebido" (RN-02).
    """
    if ctx.dry_run:
        return
    primeira = entradas[0] if entradas else {}
    with SessionLocal() as s:
        s.execute(text("""
            UPDATE public.eskolare_orders
            SET conta_azul_parcelas = CAST(:j AS jsonb),
                conta_azul_receita_id = :ev, conta_azul_parcela_id = :p,
                conta_azul_descricao_enviada = COALESCE(:d, conta_azul_descricao_enviada)
            WHERE eskolare_uid = :uid
        """), {"j": json.dumps(entradas, default=str), "ev": primeira.get("evento_id"),
               "p": primeira.get("parcela_id"), "d": descricao, "uid": str(order_uid)})
        if payment_uid:
            s.execute(text("UPDATE public.eskolare_payments SET status_envio = 'ENVIADO', mensagem_erro = NULL, "
                           "conta_azul_ambiente = :amb WHERE eskolare_uid = :uid"), {"amb": ctx.ambiente, "uid": payment_uid})
        s.commit()


def _conciliar_tardios(ambiente: str) -> None:
    """RN-04: payment autorizado DEPOIS de a order ter sido enviada pelo total: já está coberto por aquela entrada."""
    with SessionLocal() as s:
        n = s.execute(text("""
            UPDATE public.eskolare_payments p SET status_envio = 'ENVIADO', mensagem_erro = NULL, conta_azul_ambiente = :amb
            FROM public.eskolare_orders o
            WHERE o.eskolare_uid = p.order_uid AND p.status = 'authorized' AND p.status_envio IN ('PENDENTE_ENVIO', 'ERRO')
              AND EXISTS (SELECT 1 FROM jsonb_array_elements(o.conta_azul_parcelas) e WHERE e->>'payment_uid' IS NULL)
        """), {"amb": ambiente}).rowcount
        s.commit()
    if n:
        logger.info("[sync_ca] %d payments já cobertos pela entrada do pedido", n)


def _recuperar_enviando() -> None:
    """RN-10: itens presos em ENVIANDO (processo morreu no meio). Só roda com o lock na mão.

    A tentativa já foi contada, então o próximo envio consulta o CA antes de criar
    (recuperar_receita) e não duplica.
    """
    with SessionLocal() as s:
        n_o = s.execute(text("""
            UPDATE public.eskolare_orders SET status_envio = 'PENDENTE_ENVIO',
                mensagem_erro = 'Envio interrompido: a próxima tentativa confere no Conta Azul antes de criar.'
            WHERE status_envio = 'ENVIANDO'
        """)).rowcount
        s.commit()
    if n_o:
        logger.warning("[sync_ca] recuperadas → PENDENTE_ENVIO: %d orders", n_o)


def _exigir_mesmo_ambiente(ambiente: str) -> None:
    """RN-11: os pedidos são únicos, mas há 2 contas no CA. Enviado no teste ≠ enviado na produção."""
    with SessionLocal() as s:
        outro = s.execute(text("""
            SELECT conta_azul_ambiente FROM public.eskolare_orders
            WHERE conta_azul_ambiente <> :a AND (status_envio <> 'PENDENTE_ENVIO' OR conta_azul_parcelas <> '[]'::jsonb)
            LIMIT 1
        """), {"a": ambiente}).scalar()
    if outro:
        raise AmbienteDivergenteError(
            f"Há pedidos enviados à conta de {'teste' if outro == 'development' else 'produção'}. "
            "Antes de enviar a outra conta, rode o SQL de virada (migrations/virada_producao.sql).")


# --- receitas ----------------------------------------------------------------------
def _carregar_orders(corte) -> list[dict]:
    with SessionLocal() as s:
        return [dict(r) for r in s.execute(SQL_ORDERS, {"corte": corte, "max": MAX_TENTATIVAS}).mappings()]


def _carregar_orders_por_uid(uids: list[str]) -> list[dict]:
    if not uids:
        return []
    with SessionLocal() as s:
        return [dict(r) for r in s.execute(SQL_ORDERS_POR_UID, {"uids": uids}).mappings()]


def _motivo_pulado(p: dict) -> str | None:
    """Por que um pagamento (ou pedido avulso) escolhido na tela não pode ser enviado (None = pode)."""
    if p.get("tem_payment"):                              # RN-03: cada pagamento gera a sua receita
        return "pedido tem pagamento autorizado: envie pelos pagamentos"
    if p["status_envio"] == "IGNORADO":                   # RN-09
        return "ignorado"
    if p["status_envio"] == "ENVIADO":                    # RN-10
        return "já enviado"
    if p["status"] != "authorized":
        return "pagamento não autorizado"
    if not p["order_uid"] or p["order_status"] is None:
        return "pedido ainda não sincronizado"
    if p["order_status"] not in STATUS_ORDER_ELEGIVEIS:   # RN-01
        return "pedido não faturado nem entregue"
    if not p["no_corte"]:                                 # RN-01
        return "pedido anterior à data de corte"
    if "VERIFICAR_MANUAL" in (p["status_envio"], p["order_envio"]):
        return "precisa de verificação manual no Conta Azul"
    return None


def _classificar_selecionados(uids: list[str], corte, sql=SQL_SELECIONADOS) -> tuple[list[dict], list[dict]]:
    """(itens que podem ser enviados, [{code, motivo}] dos pulados). `sql`: payments ou orders avulsas."""
    if not uids:
        return [], []
    with SessionLocal() as s:
        rows = [dict(r) for r in s.execute(sql, {"uids": uids, "corte": corte}).mappings()]
    aptos, pulados = [], []
    for r in rows:
        motivo = _motivo_pulado(r)
        if motivo:
            pulados.append({"code": r["code"] or str(r["eskolare_uid"]), "motivo": motivo})
        else:
            aptos.append(r)
    achados = {str(r["eskolare_uid"]) for r in rows}
    pulados += [{"code": u, "motivo": "não encontrado"} for u in uids if u not in achados]
    return aptos, pulados


def _sem_receita(order: dict, payments: list[dict]) -> list[dict]:
    """RN-10: payments ainda sem entrada. RN-04: `payment_uid` nulo = order enviada pelo total, cobre qualquer payment."""
    feitos = {e.get("payment_uid") for e in order.get("conta_azul_parcelas") or []}
    return [] if None in feitos else [p for p in payments if str(p["eskolare_uid"]) not in feitos]


def _exige_escolha(order: dict, ativos: list[dict]) -> bool:
    """RN-13: 2+ payments autorizados e algum sem entrada → quem decide é o usuário."""
    return len(ativos) > 1 and bool(_sem_receita(order, ativos))


def _planejar(ctx: _Ctx, orders: list[dict], por_order: dict[str, list]) -> list[tuple[dict, list[dict], bool]]:
    """(order, payments a enviar, parcial) de cada order a processar.

    - RN-07: cliente sem identidade confirmada fica de fora, sem virar erro nem gastar tentativa.
    - RN-09: IGNORADO nunca entra; order com TODOS os payments ignorados é descartada
      (não pode cair na RN-04, que cria receita com o total).
    - RN-13: no envio geral, order com vários payments espera a escolha do usuário.
    - Envio manual: só os selecionados (a seleção É a escolha). `parcial` = ainda sobra payment sem receita
      na order, então ela não pode virar ENVIADO (RN-03).
    """
    plano = []
    for o in orders:
        todos = por_order.get(str(o["eskolare_uid"]), [])
        ativos = [p for p in todos if p.get("status_envio") != "IGNORADO"]
        if todos and not ativos:                 # RN-09: todos ignorados
            continue
        # RN-07: sem identidade não cria receita. Order já com todas as receitas segue (só fecha o estado)
        if ctx.pessoa(o) is None and (_sem_receita(o, ativos) or not ativos):
            alvo = ativos if ctx.selecionados is None else [p for p in ativos if str(p["eskolare_uid"]) in ctx.selecionados]
            if not ativos and ctx.selecionados is not None:
                alvo = [{"eskolare_uid": None, "code": o["order_number"]}]
            if _sem_receita(o, alvo) or not ativos:
                ctx.stats["aguardando_identidade"] += 1
                if ctx.selecionados is not None:
                    ctx.pulados += [{"code": p["code"], "motivo": "identidade do cliente não confirmada"} for p in alvo]
            continue
        if ctx.selecionados is None and _exige_escolha(o, ativos):
            ctx.stats["aguardando_escolha"] += 1
            continue
        if ctx.selecionados is None or (not todos and str(o["eskolare_uid"]) in ctx.orders_avulsas):
            plano.append((o, ativos, False))
            continue
        escolhidos = [p for p in ativos if str(p["eskolare_uid"]) in ctx.selecionados]
        if not _sem_receita(o, escolhidos):      # entrada já existe
            continue
        outros = [p for p in ativos if str(p["eskolare_uid"]) not in ctx.selecionados]
        plano.append((o, escolhidos, bool(_sem_receita(o, outros))))
    return plano


def _payments_por_order(order_uids: list[str]) -> dict[str, list]:
    if not order_uids:
        return {}
    with SessionLocal() as s:
        rows = s.execute(SQL_PAYMENTS_DAS_ORDERS, {"uids": order_uids}).mappings().all()
    agrupado: dict[str, list] = {}
    for r in rows:
        agrupado.setdefault(str(r["order_uid"]), []).append(dict(r))
    return agrupado


def _enviar_order(ctx: _Ctx, order: dict, payments: list[dict], enviados: set) -> None:
    """Cria 1 receita em aberto (N parcelas) para cada payment da order que ainda não tem entrada.

    As parcelas ficam EM ABERTO no CA: não acrescentar baixa aqui (RN-02).
    """
    entradas: list[dict] = list(order.get("conta_azul_parcelas") or [])
    if not payments and entradas:   # RN-04: payment estornado depois do envio, a entrada dele já existe
        return
    if not payments:   # RN-04: sem payment autorizado, 1 entrada com o total
        payments = [{"eskolare_uid": None, "code": order["order_number"], "amount": order["total"],
                     "installments": 1, "installment_amount": None, "payment_method": None}]
    alvos = _sem_receita(order, payments)
    if not alvos:
        return

    desc_order = ca.montar_descricao(order["customer_name"], order["order_number"], order["groups"])
    # RN-06: uma categoria para o pedido inteiro, a do item mais caro
    categoria, mapeado = ca.escolher_categoria(
        order["groups"], ctx.categoria_padrao, mapear=categorias.obter_uuid_produto_eskolare)
    if not mapeado:
        ctx.stats["sem_mapeamento"] += 1
    id_cliente = ctx.contato(ctx.pessoa(order))            # RN-08: 1 contato por pessoa
    data_base = ca.data_local(order["date_authorized"] or order["date_created"])

    for p in alvos:                                        # RN-03: 1 receita por payment
        # RN-05: vence quando a Eskolare liquida cada parcela, se as transações já chegaram
        liquidacoes = vencimentos_por_liquidacao(str(p["eskolare_uid"]), max(int(p["installments"] or 1), 1)) \
            if p["eskolare_uid"] else None
        parcelas = ca.montar_parcelas(p["amount"], p["installments"], p["installment_amount"], data_base, liquidacoes)
        metodo = ca.metodo_pagamento_ca(p["payment_method"])
        referencia = f"ESK-{p['code']}"
        # RN-10: houve tentativa antes, a receita pode existir no CA sem termos salvo os ids
        achada = ca.recuperar_receita(referencia, order["order_number"], parcelas, outro_vencimento=data_base) \
            if order.get("tentativas_envio") else None
        evento_id, parcela_ids = achada or ca.criar_evento_financeiro(
            data_competencia=data_base, valor=Decimal(p["amount"]),
            descricao=f"{desc_order} [Ref: {referencia}]", desc_parcela=desc_order,
            observacao=f"Eskolare {order['order_number']}", id_cliente=id_cliente,
            conta_id=ctx.conta_id, categoria_id=categoria, parcelas=parcelas, metodo=metodo,
            referencia=referencia,
        )
        payment_uid = str(p["eskolare_uid"]) if p["eskolare_uid"] else None
        entradas += [{
            "payment_uid": payment_uid, "payment_code": p["code"], "evento_id": evento_id,
            "parcela_id": pid, "numero": parc["numero"], "total_parcelas": parc["total_parcelas"],
            "vencimento": parc["vencimento"].isoformat(), "valor": str(parc["valor"]),
            "metodo": metodo,
        } for parc, pid in zip(parcelas, parcela_ids)]
        _salvar_parcelas(ctx, order["eskolare_uid"], entradas, desc_order, payment_uid)   # commit por receita
        enviados.add(payment_uid)
        ctx.stats["receitas"] += 1
        ctx.stats["parcelas"] += len(parcelas)
        logger.info("[sync_ca] receita order=%s payment=%s parcelas=%d valor=%s",
                    order["order_number"], p["code"], len(parcelas), p["amount"])


def _processar_order(ctx: _Ctx, order: dict, payments: list[dict], parcial: bool = False) -> None:
    """Máquina de estados em volta de _enviar_order. ContaAzulAuthError sobe (aborta o sync).

    `parcial`: a order ainda tem payments a enviar → volta a PENDENTE_ENVIO.
    """
    anterior = order["status_envio"]
    enviados: set = set()      # payments com entrada criada nesta execução

    def falhar(status: str, msg: str, delta: int = 0) -> None:
        """Order e payments ainda sem entrada ficam com o mesmo estado e motivo."""
        _marcar(ctx, "order", order["eskolare_uid"], status, msg[:4000], delta_tentativas=delta)
        for p in _sem_receita(order, payments):
            if str(p["eskolare_uid"]) not in enviados:
                _marcar(ctx, "payment", p["eskolare_uid"], status, msg[:4000])

    _marcar(ctx, "order", order["eskolare_uid"], "ENVIANDO", delta_tentativas=1)
    try:
        _enviar_order(ctx, order, payments, enviados)
    except ContaAzulAuthError:
        _marcar(ctx, "order", order["eskolare_uid"], anterior, delta_tentativas=-1)   # não conta como erro
        raise
    except contatos.RevisarIdentidadeError as exc:   # RN-08: depende do usuário, não gasta tentativa
        logger.warning("[sync_ca] order=%s: %s", order["order_number"], exc)
        falhar("ERRO", str(exc), delta=-1)
        ctx.stats["erros"] += 1
    except ca.RespostaIncompletaError as exc:
        logger.error("[sync_ca] order=%s resposta incompleta: %s", order["order_number"], exc)
        falhar("VERIFICAR_MANUAL", str(exc))
        ctx.stats["verificar_manual"] += 1
    except Exception as exc:
        logger.error("[sync_ca] order=%s falhou: %s", order["order_number"], exc)
        falhar("ERRO", str(exc))
        ctx.stats["erros"] += 1
    else:
        if parcial:
            _marcar(ctx, "order", order["eskolare_uid"], "PENDENTE_ENVIO", delta_tentativas=-1)
        else:
            _marcar(ctx, "order", order["eskolare_uid"], "ENVIADO")


# --- orquestração ----------------------------------------------------------------------------
def _sync_eventos(payment_uids: list[str] | None = None, order_uids: list[str] | None = None) -> Iterator[dict]:
    """starting → started → progress → done. Exceções fatais sobem.

    Envio manual: `payment_uids` e/ou `order_uids` (estas, só sem payment autorizado).
    Ambos None = todos os elegíveis.
    """
    t0 = time.time()
    s = get_settings()
    with engine.connect() as lock_conn:   # lock de execução vive enquanto o sync roda
        obtido = lock_conn.execute(text("SELECT pg_try_advisory_lock(hashtext(:k))"), {"k": LOCK_SYNC}).scalar()
        lock_conn.commit()   # lock é de sessão: sobrevive ao commit; evita "idle in transaction"
        if not obtido:
            raise SyncEmAndamentoError("Já existe uma sincronização do Conta Azul em andamento.")
        try:
            yield {"status": "starting", "dry_run": s.dry_run}
            cfg = obter_configuracao_atual() or {}
            categorias.invalidar_cache_categorias()   # mapeamento pode ter mudado em outro processo
            ctx = _Ctx(dry_run=s.dry_run, ambiente=s.env, conta_id=cfg.get("conta_financeira"),
                       categoria_padrao=cfg.get("categoria"), identidades=identidade.carregar_para_envio())
            if not ctx.conta_id:
                raise ValueError("Conta financeira padrão não configurada. Defina em Configurações.")
            if not ctx.dry_run:
                _exigir_mesmo_ambiente(s.env)
                _get_valid_access_token()   # falha de auth aparece antes de mexer em qualquer item
                _recuperar_enviando()
                _conciliar_tardios(s.env)
            logger.info("[sync_ca] iniciando env=%s dry_run=%s data_corte=%s", s.env, ctx.dry_run, s.data_corte)

            if payment_uids is None and order_uids is None:
                orders = _carregar_orders(s.data_corte)
            else:
                aptos, pulados = _classificar_selecionados(list(dict.fromkeys(payment_uids or [])), s.data_corte)
                avulsas, outros = _classificar_selecionados(list(dict.fromkeys(order_uids or [])), s.data_corte,
                                                            SQL_ORDERS_SELECIONADAS)
                ctx.pulados = pulados + outros
                ctx.selecionados = {str(p["eskolare_uid"]) for p in aptos}
                ctx.orders_avulsas = {str(o["eskolare_uid"]) for o in avulsas}
                orders = _carregar_orders_por_uid(list({str(p["order_uid"]) for p in aptos + avulsas}))
            por_order = _payments_por_order([str(o["eskolare_uid"]) for o in orders])
            plano = _planejar(ctx, orders, por_order)
            yield from _processar_plano(ctx, plano)
            if not ctx.dry_run:   # entradas novas: as parcelas já sacadas podem ir para a baixa (RN-02)
                ctx.stats |= fila_baixas.reavaliar_pagamentos(
                    [str(p["eskolare_uid"]) for _, ps, _ in plano for p in ps if p.get("eskolare_uid")])

            final = {"total": len(plano), "inseridos": ctx.stats["receitas"], **ctx.stats, "pulados": ctx.pulados, "dry_run": ctx.dry_run, "duracao_s": round(time.time() - t0, 2)}
            logger.info("[sync_ca] concluído %s", final)
            yield {"status": "done", **final}
        finally:
            lock_conn.execute(text("SELECT pg_advisory_unlock(hashtext(:k))"), {"k": LOCK_SYNC})
            lock_conn.commit()


def _processar_plano(ctx: _Ctx, plano: list) -> Iterator[dict]:
    """Envia cada order do plano emitindo started + progress."""
    total = len(plano)
    yield {"status": "started", "total_estimado": total, "dry_run": ctx.dry_run}
    for i, item in enumerate(plano, 1):
        _processar_order(ctx, *item)
        # Envio real: a cada item (são segundos por pedido, e é no yield que o cancelamento é percebido)
        if not ctx.dry_run or i % PROGRESSO_A_CADA == 0 or i == total:
            yield {"status": "progress", "page": i, "total_so_far": i, "total_estimado": total,
                   "inseridos": ctx.stats["receitas"], "erros": ctx.stats["erros"], "dry_run": ctx.dry_run}


def mensagem_erro(exc: Exception) -> str:
    """Mensagem segura para a UI (sem stack trace)."""
    if isinstance(exc, ContaAzulAuthError):
        return f"Reconecte o Conta Azul. {exc}"
    if isinstance(exc, (SyncEmAndamentoError, AmbienteDivergenteError, ValueError)):
        return str(exc)
    return "Erro interno no sync do Conta Azul. Consulte os logs do servidor."


def sync_conta_azul() -> dict:
    """Sync bloqueante (cron/CLI). Retorna as stats do `done`."""
    final: dict = {}
    for evento in _sync_eventos():
        final = evento
    final.pop("status", None)
    return final


def sync_conta_azul_stream(payment_uids: list[str] | None = None, order_uids: list[str] | None = None) -> Iterator[str]:
    """Eventos SSE para a UI. Com uids, só os itens escolhidos."""
    try:
        for evento in _sync_eventos(payment_uids, order_uids):
            yield _sse(evento)
    except GeneratorExit:
        logger.warning("[sync_ca] cliente desconectou; sync interrompido")
        raise
    except Exception as exc:
        logger.exception("[sync_ca] falha fatal")
        yield _sse({"status": "error", "message": mensagem_erro(exc)})


# --- ignorar / restaurar (soft delete) -------------------------------------------------------
def _exigir_sync_parado(s) -> None:
    """Mesmo lock do sync: ele já pode ter o pagamento na fila. Solto no fim da transação."""
    if not s.execute(text("SELECT pg_try_advisory_xact_lock(hashtext(:k))"), {"k": LOCK_SYNC}).scalar():
        raise SyncEmAndamentoError("Há uma sincronização do Conta Azul em andamento. Tente novamente ao terminar.")


def _status_payment(s, uid: str) -> str:
    row = s.execute(text("SELECT status_envio FROM public.eskolare_payments WHERE eskolare_uid = CAST(:u AS uuid)"),
                    {"u": uid}).first()
    if row is None:
        raise PagamentoNaoEncontradoError("Pagamento não encontrado.")
    return row.status_envio


def ignorar_payment(uid: str) -> None:
    """RN-09: status_envio → IGNORADO. Só antes de existir receita no CA. Idempotente."""
    with SessionLocal() as s:
        _exigir_sync_parado(s)
        if _status_payment(s, uid) == "IGNORADO":
            return
        n = s.execute(text("""
            UPDATE public.eskolare_payments p SET status_envio = 'IGNORADO', mensagem_erro = NULL
            WHERE p.eskolare_uid = CAST(:u AS uuid) AND p.status_envio IN ('PENDENTE_ENVIO', 'ERRO')
              AND NOT EXISTS (
                SELECT 1 FROM public.eskolare_orders o, jsonb_array_elements(o.conta_azul_parcelas) e
                WHERE o.eskolare_uid = p.order_uid AND e->>'payment_uid' = p.eskolare_uid::text)
        """), {"u": uid}).rowcount
        if not n:
            raise AcaoInvalidaError("Este pagamento já foi enviado ao Conta Azul e não pode ser ignorado.")
        s.commit()
    logger.info("[sync_ca] payment=%s ignorado", uid)


def restaurar_payment(uid: str) -> None:
    """RN-09: desfaz o ignorar. Reabre a order, que pode ter virado ENVIADO sem este payment."""
    with SessionLocal() as s:
        _exigir_sync_parado(s)
        if _status_payment(s, uid) != "IGNORADO":
            raise AcaoInvalidaError("Este pagamento não está ignorado.")
        s.execute(text("""
            UPDATE public.eskolare_orders SET status_envio = 'PENDENTE_ENVIO'
            WHERE status_envio = 'ENVIADO' AND eskolare_uid =
                (SELECT order_uid FROM public.eskolare_payments WHERE eskolare_uid = CAST(:u AS uuid))
        """), {"u": uid})
        s.execute(text("UPDATE public.eskolare_payments SET status_envio = 'PENDENTE_ENVIO', tentativas_envio = 0 "
                       "WHERE eskolare_uid = CAST(:u AS uuid)"), {"u": uid})
        s.commit()
    logger.info("[sync_ca] payment=%s restaurado", uid)


def listar_escolhas() -> list[dict]:
    """RN-13: pedidos que esperam o usuário escolher quais pagamentos viram entrada."""
    with SessionLocal() as s:
        return [dict(r) for r in s.execute(SQL_ESCOLHAS, {"corte": get_settings().data_corte}).mappings()]


# --- resumo para o Dashboard ---------------------------------------------------------------
def resumo_status() -> dict:
    """Contagens de envio (só banco, não chama o CA)."""
    s = get_settings()
    with SessionLocal() as sess:
        o = sess.execute(text("""
            SELECT COUNT(*) FILTER (WHERE status_envio = 'PENDENTE_ENVIO') AS pendentes,
                   COUNT(*) FILTER (WHERE status_envio = 'ERRO') AS erros,
                   COUNT(*) FILTER (WHERE status_envio = 'VERIFICAR_MANUAL') AS verificar,
                   COUNT(*) FILTER (WHERE status_envio = 'ENVIADO') AS enviados
            FROM public.eskolare_orders o
            LEFT JOIN (SELECT order_uid, BOOL_AND(status_envio = 'IGNORADO') AS todos_ignorados
                       FROM public.eskolare_payments WHERE status = 'authorized' GROUP BY order_uid) ig
              ON ig.order_uid = o.eskolare_uid
            WHERE o.status IN ('invoiced', 'delivered') AND o.date_created >= :c
              AND NOT COALESCE(ig.todos_ignorados, FALSE)
        """), {"c": s.data_corte}).mappings().one()
        sem_identidade = sess.execute(text("""
            SELECT COUNT(*) FROM public.eskolare_orders o
            WHERE o.status IN ('invoiced', 'delivered') AND o.date_created >= :c AND o.status_envio <> 'ENVIADO'
              AND NOT EXISTS (
                SELECT 1 FROM public.eskolare_customers cu
                JOIN public.identidade_membro m ON m.origem = 'eskolare' AND m.chave = cu.eskolare_uid::text
                WHERE lower(trim(cu.email)) = lower(trim(o.customer_email)))
              AND (NOT EXISTS (SELECT 1 FROM public.eskolare_payments p
                               WHERE p.order_uid = o.eskolare_uid AND p.status = 'authorized')
                   OR EXISTS (SELECT 1 FROM public.eskolare_payments p WHERE p.order_uid = o.eskolare_uid
                              AND p.status = 'authorized' AND p.status_envio <> 'IGNORADO'))
        """), {"c": s.data_corte}).scalar()
        escolhas = sess.execute(text(f"SELECT COUNT(*) FROM (SELECT 1 {_FROM_ESCOLHA}) x"), {"corte": s.data_corte}).scalar()
        cfg_ok = sess.execute(text(
            f"SELECT COUNT(*) FROM {tabela('conta_azul_config')} WHERE conta_financeira <> ''")).scalar() > 0
    return {
        "dry_run": s.dry_run, "data_corte": s.data_corte.isoformat(), "config_ok": cfg_ok,
        "pendentes": o["pendentes"], "enviados": o["enviados"], "erros": o["erros"], "verificar_manual": o["verificar"],
        "aguardando_identidade": sem_identidade, "aguardando_escolha": escolhas,
    }
