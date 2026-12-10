"""Orquestrador Eskolare → Conta Azul (2 passes, SSE).

Passo 1 (receitas): cada payment `authorized` de uma order elegível vira 1 conta a
receber com N parcelas (N = installments). Entradas gravadas em
`eskolare_orders.conta_azul_parcelas` logo após cada POST.
Passo 2 (baixas): cada parcela sem `baixa_id` recebe a baixa (GET antes do POST).

Com `payment_uids`, processa só os pagamentos escolhidos na tela (mesmo lock e SSE).
Pagamentos IGNORADO nunca são enviados. Pedido só gera receita se o cliente tiver identidade
confirmada (tela Identidades).

Lê só eskolare_orders / eskolare_payments (+ tabelas de apoio do CA).
Commit por chamada ao CA (exceção documentada à regra de lote: perder um id
retornado pelo CA = duplicar receita/baixa). Em DRY_RUN nada é gravado.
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
from app.services import identidade
from . import categorias, contatos, receitas as ca
from .auth import ContaAzulAuthError, _get_valid_access_token
from .configuracoes import obter_configuracao_atual
from .settings import get_settings, tabela

logger = logging.getLogger("conta_azul.sync")

MAX_TENTATIVAS = 5
PROGRESSO_A_CADA = 10
LOCK_SYNC = "ca_sync"
STATUS_ORDER_ELEGIVEIS = ("invoiced", "delivered")

# Estados em que o item entra no sync: pendente, ou erro com tentativas sobrando
_FILTRO_RETRY = "(status_envio = 'PENDENTE_ENVIO' OR (status_envio = 'ERRO' AND tentativas_envio < :max))"

_COLUNAS_ORDER = """eskolare_uid, order_number, customer_name, customer_cpf, customer_email, total, groups,
           date_authorized, date_created, status_envio, tentativas_envio, conta_azul_parcelas"""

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

# Inclui os IGNORADO: sem eles, um pedido todo ignorado pareceria "sem pagamento"
SQL_PAYMENTS_DAS_ORDERS = text("""
    SELECT eskolare_uid, order_uid, code, amount, installments, installment_amount, payment_method, date_paid,
           status_envio
    FROM public.eskolare_payments
    WHERE order_uid = ANY(CAST(:uids AS uuid[])) AND status = 'authorized'
    ORDER BY code
""")

SQL_PAYMENTS_PARA_BAIXA = text(f"""
    SELECT p.eskolare_uid, p.order_uid, p.code, p.payment_method, p.date_paid, p.status_envio,
           p.tentativas_envio, o.order_number
    FROM public.eskolare_payments p
    JOIN public.eskolare_orders o ON o.eskolare_uid = p.order_uid
    WHERE p.status = 'authorized' AND {_FILTRO_RETRY.replace('status_envio', 'p.status_envio').replace('tentativas_envio', 'p.tentativas_envio')}
      AND EXISTS (SELECT 1 FROM jsonb_array_elements(o.conta_azul_parcelas) e
                  WHERE e->>'payment_uid' = p.eskolare_uid::text AND e->>'baixa_id' IS NULL)
    ORDER BY o.date_created, p.code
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


@dataclass
class _Ctx:
    dry_run: bool
    ambiente: str
    conta_id: str
    categoria_padrao: str | None
    stats: dict = field(default_factory=lambda: {
        "receitas": 0, "baixas": 0, "erros": 0, "aguardando": 0, "sem_mapeamento": 0, "verificar_manual": 0,
        "aguardando_identidade": 0})
    # Envio manual: só estes payments. None = sync geral
    selecionados: set[str] | None = None
    # {e-mail: pessoa} das identidades confirmadas pelo usuário
    identidades: dict[str, dict] = field(default_factory=dict)
    pulados: list[dict] = field(default_factory=list)
    # DRY_RUN: entradas fake por order (o banco não é tocado)
    memoria: dict[str, list[dict]] = field(default_factory=dict)
    # Cache só desta execução: {identidade: contato} (a mesma pessoa tem vários pedidos)
    _contatos: dict[str, str] = field(default_factory=dict)

    def pessoa(self, order: dict) -> dict | None:
        return self.identidades.get((order.get("customer_email") or "").strip().lower())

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


def _salvar_parcelas(ctx: _Ctx, order_uid: Any, entradas: list[dict], descricao: str | None = None) -> None:
    """Grava o JSONB inteiro + ids da 1ª parcela (atalho para buscas)."""
    if ctx.dry_run:
        ctx.memoria[str(order_uid)] = entradas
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
        s.commit()


def _ler_parcelas(ctx: _Ctx, order_uid: Any) -> list[dict]:
    """Entradas atuais do JSONB (relidas do banco: outro payment da mesma order pode ter mudado)."""
    if ctx.dry_run:
        return ctx.memoria.get(str(order_uid), [])
    with SessionLocal() as s:
        return s.execute(text("SELECT conta_azul_parcelas FROM public.eskolare_orders WHERE eskolare_uid = :u"),
                         {"u": str(order_uid)}).scalar() or []


def _recuperar_enviando() -> None:
    """Itens presos em ENVIANDO (processo morreu no meio). Só roda com o lock na mão.

    A tentativa já foi contada, então o próximo envio consulta o CA antes de criar
    (recuperar_receita / buscar_baixa) e não duplica.
    """
    with SessionLocal() as s:
        n_o = s.execute(text("""
            UPDATE public.eskolare_orders SET status_envio = 'PENDENTE_ENVIO',
                mensagem_erro = 'Envio interrompido: a próxima tentativa confere no Conta Azul antes de criar.'
            WHERE status_envio = 'ENVIANDO'
        """)).rowcount
        n_p = s.execute(text("UPDATE public.eskolare_payments SET status_envio = 'PENDENTE_ENVIO' "
                             "WHERE status_envio = 'ENVIANDO'")).rowcount
        s.commit()
    if n_o or n_p:
        logger.warning("[sync_ca] recuperados → PENDENTE_ENVIO: %d orders, %d payments", n_o, n_p)


def _exigir_mesmo_ambiente(ambiente: str) -> None:
    """Os pedidos são únicos, mas há 2 contas no CA. Enviado no teste ≠ enviado na produção."""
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


# --- passo 1: receitas ----------------------------------------------------------------------
def _carregar_orders(corte) -> list[dict]:
    with SessionLocal() as s:
        return [dict(r) for r in s.execute(SQL_ORDERS, {"corte": corte, "max": MAX_TENTATIVAS}).mappings()]


def _carregar_orders_por_uid(uids: list[str]) -> list[dict]:
    if not uids:
        return []
    with SessionLocal() as s:
        return [dict(r) for r in s.execute(SQL_ORDERS_POR_UID, {"uids": uids}).mappings()]


def _motivo_pulado(p: dict) -> str | None:
    """Por que um pagamento escolhido na tela não pode ser enviado (None = pode)."""
    if p["status_envio"] == "IGNORADO":
        return "ignorado"
    if p["status_envio"] == "ENVIADO":
        return "já enviado"
    if p["status"] != "authorized":
        return "pagamento não autorizado"
    if not p["order_uid"] or p["order_status"] is None:
        return "pedido ainda não sincronizado"
    if p["order_status"] not in STATUS_ORDER_ELEGIVEIS:
        return "pedido não faturado nem entregue"
    if not p["no_corte"]:
        return "pedido anterior à data de corte"
    if "VERIFICAR_MANUAL" in (p["status_envio"], p["order_envio"]):
        return "precisa de verificação manual no Conta Azul"
    return None


def _classificar_selecionados(uids: list[str], corte) -> tuple[list[dict], list[dict]]:
    """(payments que podem ser enviados, [{code, motivo}] dos pulados)."""
    with SessionLocal() as s:
        rows = [dict(r) for r in s.execute(SQL_SELECIONADOS, {"uids": uids, "corte": corte}).mappings()]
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
    feitos = {e.get("payment_uid") for e in order.get("conta_azul_parcelas") or []}
    return [p for p in payments if str(p["eskolare_uid"]) not in feitos]


def _planejar(ctx: _Ctx, orders: list[dict], por_order: dict[str, list]) -> list[tuple[dict, list[dict], bool]]:
    """(order, payments a enviar, parcial) de cada order que entra no passo 1.

    - IGNORADO nunca entra; order com TODOS os payments ignorados é descartada
      (não pode cair na regra "sem payment", que cria receita com o total).
    - Envio manual: só os selecionados. `parcial` = ainda sobra payment sem receita
      na order, então ela não pode virar ENVIADO.
    """
    plano = []
    for o in orders:
        todos = por_order.get(str(o["eskolare_uid"]), [])
        ativos = [p for p in todos if p.get("status_envio") != "IGNORADO"]
        if todos and not ativos:
            continue
        # Sem identidade não cria receita. Order já com todas as receitas segue (só fecha o estado)
        if ctx.pessoa(o) is None and (_sem_receita(o, ativos) or not ativos):
            alvo = ativos if ctx.selecionados is None else [p for p in ativos if str(p["eskolare_uid"]) in ctx.selecionados]
            if _sem_receita(o, alvo) or not ativos:
                ctx.stats["aguardando_identidade"] += 1
                if ctx.selecionados is not None:
                    ctx.pulados += [{"code": p["code"], "motivo": "identidade do cliente não confirmada"} for p in alvo]
            continue
        if ctx.selecionados is None:
            plano.append((o, ativos, False))
            continue
        escolhidos = [p for p in ativos if str(p["eskolare_uid"]) in ctx.selecionados]
        if not _sem_receita(o, escolhidos):      # receita já existe: só falta a baixa (passo 2)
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


def _enviar_order(ctx: _Ctx, order: dict, payments: list[dict]) -> None:
    """Cria 1 receita (N parcelas) para cada payment da order que ainda não tem entradas."""
    entradas: list[dict] = list(order.get("conta_azul_parcelas") or [])
    ja_enviados = {e.get("payment_uid") for e in entradas}
    if not payments:   # order sem payment autorizado: 1 receita à vista com o total, sem baixa
        payments = [{"eskolare_uid": None, "code": order["order_number"], "amount": order["total"],
                     "installments": 1, "installment_amount": None, "payment_method": None}]
    alvos = [p for p in payments if (str(p["eskolare_uid"]) if p["eskolare_uid"] else None) not in ja_enviados]
    if not alvos:
        return

    desc_order = ca.montar_descricao(order["customer_name"], order["order_number"], order["groups"])
    categoria, mapeado = ca.escolher_categoria(
        order["groups"], ctx.categoria_padrao, mapear=categorias.obter_uuid_produto_eskolare)
    if not mapeado:
        ctx.stats["sem_mapeamento"] += 1
    id_cliente = ctx.contato(ctx.pessoa(order))
    data_base = ca.data_local(order["date_authorized"] or order["date_created"])

    for p in alvos:
        parcelas = ca.montar_parcelas(p["amount"], p["installments"], p["installment_amount"], data_base)
        metodo = ca.metodo_pagamento_ca(p["payment_method"])
        referencia = f"ESK-{p['code']}"
        # Houve tentativa antes: a receita pode existir no CA sem termos salvo os ids
        achada = ca.recuperar_receita(referencia, order["order_number"], parcelas) if order.get("tentativas_envio") else None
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
            "metodo": metodo, "baixa_id": None,
        } for parc, pid in zip(parcelas, parcela_ids)]
        _salvar_parcelas(ctx, order["eskolare_uid"], entradas, desc_order)   # commit por receita
        ctx.stats["receitas"] += 1
        logger.info("[sync_ca] receita order=%s payment=%s parcelas=%d valor=%s",
                    order["order_number"], p["code"], len(parcelas), p["amount"])


def _processar_order(ctx: _Ctx, order: dict, payments: list[dict], parcial: bool = False) -> None:
    """Máquina de estados em volta de _enviar_order. ContaAzulAuthError sobe (aborta o sync).

    `parcial`: a order ainda tem payments a enviar → volta a PENDENTE_ENVIO.
    """
    anterior = order["status_envio"]
    _marcar(ctx, "order", order["eskolare_uid"], "ENVIANDO", delta_tentativas=1)
    try:
        _enviar_order(ctx, order, payments)
    except ContaAzulAuthError:
        _marcar(ctx, "order", order["eskolare_uid"], anterior, delta_tentativas=-1)   # não conta como erro
        raise
    except contatos.RevisarIdentidadeError as exc:   # depende do usuário: não gasta tentativa
        logger.warning("[sync_ca] order=%s: %s", order["order_number"], exc)
        _marcar(ctx, "order", order["eskolare_uid"], "ERRO", str(exc), delta_tentativas=-1)
        ctx.stats["erros"] += 1
        ctx.stats["aguardando"] += len(payments)
    except ca.RespostaIncompletaError as exc:
        logger.error("[sync_ca] order=%s resposta incompleta: %s", order["order_number"], exc)
        _marcar(ctx, "order", order["eskolare_uid"], "VERIFICAR_MANUAL", str(exc))
        ctx.stats["verificar_manual"] += 1
        ctx.stats["aguardando"] += len(payments)
    except Exception as exc:
        logger.error("[sync_ca] order=%s falhou: %s", order["order_number"], exc)
        _marcar(ctx, "order", order["eskolare_uid"], "ERRO", str(exc)[:4000])
        ctx.stats["erros"] += 1
        ctx.stats["aguardando"] += len(payments)
    else:
        if parcial:
            _marcar(ctx, "order", order["eskolare_uid"], "PENDENTE_ENVIO", delta_tentativas=-1)
        else:
            _marcar(ctx, "order", order["eskolare_uid"], "ENVIADO")


# --- passo 2: baixas ---------------------------------------------------------------------
def _baixar_payment(ctx: _Ctx, payment: dict) -> None:
    """Baixa cada parcela pendente. Se já houve tentativa, consulta antes de criar (idempotente)."""
    entradas = _ler_parcelas(ctx, payment["order_uid"])
    uid = str(payment["eskolare_uid"])
    pendentes = [e for e in entradas if e.get("payment_uid") == uid and not e.get("baixa_id")]
    data_pg = ca.data_local(payment["date_paid"])
    metodo = ca.metodo_pagamento_ca(payment["payment_method"])
    nome_metodo = (payment["payment_method"] or {}).get("name") or "-"
    ultima = None
    for e in pendentes:
        existente = ca.buscar_baixa(e["parcela_id"]) if payment.get("tentativas_envio") else None
        baixa_id = existente or ca.realizar_baixa(
            id_parcela=e["parcela_id"], data_pagamento=data_pg, valor=Decimal(e["valor"]), metodo=metodo,
            conta_id=ctx.conta_id, observacao=f"Eskolare {payment['code']} ({nome_metodo})",
        )
        e["baixa_id"] = ultima = baixa_id
        _salvar_parcelas(ctx, payment["order_uid"], entradas)   # commit por baixa
        ctx.stats["baixas"] += 1
    if ultima and not ctx.dry_run:
        with SessionLocal() as s:
            s.execute(text("UPDATE public.eskolare_payments SET conta_azul_baixa_id = :b WHERE eskolare_uid = :u"),
                      {"b": ultima, "u": uid})
            s.commit()
    logger.info("[sync_ca] baixas payment=%s parcelas=%d", payment["code"], len(pendentes))


def _processar_payment(ctx: _Ctx, payment: dict) -> None:
    anterior = payment.get("status_envio") or "PENDENTE_ENVIO"
    _marcar(ctx, "payment", payment["eskolare_uid"], "ENVIANDO", delta_tentativas=1)
    try:
        _baixar_payment(ctx, payment)
    except ContaAzulAuthError:
        _marcar(ctx, "payment", payment["eskolare_uid"], anterior, delta_tentativas=-1)
        raise
    except Exception as exc:
        logger.error("[sync_ca] baixa payment=%s falhou: %s", payment["code"], exc)
        _marcar(ctx, "payment", payment["eskolare_uid"], "ERRO", str(exc)[:4000])
        ctx.stats["erros"] += 1
    else:
        _marcar(ctx, "payment", payment["eskolare_uid"], "ENVIADO")


def _payments_para_baixa(ctx: _Ctx, payments_do_passo1: list[dict], orders: dict[str, dict]) -> list[dict]:
    """Real: query no banco. DRY_RUN: payments cujas entradas fake estão em memória."""
    if not ctx.dry_run:
        # Envio manual re-tenta mesmo quem esgotou as tentativas automáticas
        maximo = MAX_TENTATIVAS if ctx.selecionados is None else 2**31 - 1
        with SessionLocal() as s:
            rows = [dict(r) for r in s.execute(SQL_PAYMENTS_PARA_BAIXA, {"max": maximo}).mappings()]
        return [r for r in rows if ctx.selecionados is None or str(r["eskolare_uid"]) in ctx.selecionados]
    feitos = {e["payment_uid"] for ents in ctx.memoria.values() for e in ents}
    return [{**p, "order_number": orders[str(p["order_uid"])]["order_number"], "status_envio": "PENDENTE_ENVIO"}
            for p in payments_do_passo1 if str(p["eskolare_uid"]) in feitos]


# --- orquestração ----------------------------------------------------------------------------
def _sync_eventos(payment_uids: list[str] | None = None) -> Iterator[dict]:
    """starting → started/progress por fase → done. Exceções fatais sobem.

    `payment_uids`: envio manual, só destes pagamentos. None = todos os elegíveis.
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
            logger.info("[sync_ca] iniciando env=%s dry_run=%s data_corte=%s", s.env, ctx.dry_run, s.data_corte)

            # Passo 1 — receitas
            if payment_uids is None:
                orders = _carregar_orders(s.data_corte)
            else:
                aptos, ctx.pulados = _classificar_selecionados(list(dict.fromkeys(payment_uids)), s.data_corte)
                ctx.selecionados = {str(p["eskolare_uid"]) for p in aptos}
                orders = _carregar_orders_por_uid(list({str(p["order_uid"]) for p in aptos}))
            por_order = _payments_por_order([str(o["eskolare_uid"]) for o in orders])
            plano = _planejar(ctx, orders, por_order)
            yield from _fase(ctx, "receitas", plano, lambda item: _processar_order(ctx, *item))

            # Passo 2 — baixas
            todos = [p for _, ps, _ in plano for p in ps]
            mapa_orders = {str(o["eskolare_uid"]): o for o in orders}
            payments = _payments_para_baixa(ctx, todos, mapa_orders)
            yield from _fase(ctx, "baixas", payments, lambda p: _processar_payment(ctx, p))

            st = ctx.stats
            final = {"total": len(plano) + len(payments), "inseridos": st["receitas"] + st["baixas"],
                     **st, "pulados": ctx.pulados, "dry_run": ctx.dry_run, "duracao_s": round(time.time() - t0, 2)}
            logger.info("[sync_ca] concluído %s", final)
            yield {"status": "done", **final}
        finally:
            lock_conn.execute(text("SELECT pg_advisory_unlock(hashtext(:k))"), {"k": LOCK_SYNC})
            lock_conn.commit()


def _fase(ctx: _Ctx, nome: str, itens: list, processar) -> Iterator[dict]:
    """Roda uma fase emitindo started + progress (a cada PROGRESSO_A_CADA itens e no fim)."""
    total = len(itens)
    yield {"status": "started", "fase": nome, "total_estimado": total, "dry_run": ctx.dry_run}
    for i, item in enumerate(itens, 1):
        processar(item)
        # Envio real: a cada item (são segundos por pedido, e é no yield que o cancelamento é percebido)
        if not ctx.dry_run or i % PROGRESSO_A_CADA == 0 or i == total:
            yield {"status": "progress", "fase": nome, "page": i, "total_so_far": i, "total_estimado": total,
                   "inseridos": ctx.stats["receitas"] + ctx.stats["baixas"], "erros": ctx.stats["erros"],
                   "dry_run": ctx.dry_run}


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


def sync_conta_azul_stream(payment_uids: list[str] | None = None) -> Iterator[str]:
    """Eventos SSE para a UI. Com `payment_uids`, só os pagamentos escolhidos."""
    try:
        for evento in _sync_eventos(payment_uids):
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
    """status_envio → IGNORADO. Só antes de existir receita no CA. Idempotente."""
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
    """Desfaz o ignorar. Reabre a order, que pode ter virado ENVIADO sem este payment."""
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
        p = sess.execute(text("""
            SELECT COUNT(*) FILTER (WHERE p.status_envio = 'PENDENTE_ENVIO') AS pendentes,
                   COUNT(*) FILTER (WHERE p.status_envio = 'ERRO') AS erros,
                   COUNT(*) FILTER (WHERE p.status_envio = 'VERIFICAR_MANUAL') AS verificar,
                   COUNT(*) FILTER (WHERE p.status_envio = 'ENVIADO') AS enviados
            FROM public.eskolare_payments p JOIN public.eskolare_orders o ON o.eskolare_uid = p.order_uid
            WHERE p.status = 'authorized' AND o.status IN ('invoiced', 'delivered') AND o.date_created >= :c
        """), {"c": s.data_corte}).mappings().one()
        sem_identidade = sess.execute(text("""
            SELECT COUNT(*) FROM public.eskolare_orders o
            WHERE o.status IN ('invoiced', 'delivered') AND o.date_created >= :c AND o.status_envio <> 'ENVIADO'
              AND NOT EXISTS (
                SELECT 1 FROM public.eskolare_customers cu
                JOIN public.identidade_membro m ON m.origem = 'eskolare' AND m.chave = cu.eskolare_uid::text
                WHERE lower(trim(cu.email)) = lower(trim(o.customer_email)))
              AND EXISTS (SELECT 1 FROM public.eskolare_payments p WHERE p.order_uid = o.eskolare_uid
                          AND p.status = 'authorized' AND p.status_envio <> 'IGNORADO')
        """), {"c": s.data_corte}).scalar()
        cfg_ok = sess.execute(text(
            f"SELECT COUNT(*) FROM {tabela('conta_azul_config')} WHERE conta_financeira <> ''")).scalar() > 0
    return {
        "dry_run": s.dry_run, "data_corte": s.data_corte.isoformat(), "config_ok": cfg_ok,
        "pendentes": {"receitas": o["pendentes"], "baixas": p["pendentes"]},
        "enviados": {"receitas": o["enviados"], "baixas": p["enviados"]},
        "erros": {"receitas": o["erros"], "baixas": p["erros"]},
        "verificar_manual": o["verificar"] + p["verificar"],
        "aguardando_identidade": sem_identidade,
    }
