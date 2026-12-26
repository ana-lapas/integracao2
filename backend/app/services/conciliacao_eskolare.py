"""Conciliação Eskolare: pagamento → parcela (batch + installment) → transações. Só leitura
(as ações sobre o Conta Azul ficam em conciliacao_acoes.py).

Confere se o que a Eskolare registrou nas transações bate com as parcelas (`eskolare_batches`)
e com o pagamento (`eskolare_payments`). Não escreve nada e não chama API externa.

Diferenças em relação à spec (dados reais desta escola, 2026-12-20):
- 1 batch = 1 PAGAMENTO; a parcela é batch + installment (552 batches → 2.729 parcelas).
- Por parcela há 2 transações (venda + comissão) ou 3 (+ antecipação ou chargeback).
  `commission-receivable` não existe.
- Líquido = bruto − comissão − antecipação (o mesmo de baixas/regras.compute_net_amount).
"""
from __future__ import annotations

import threading
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from decimal import Decimal
from typing import Any, TypeVar

from sqlalchemy import text

from app.database import SessionLocal
from app.services.conta_azul.settings import get_settings

TOLERANCIA = Decimal("0.01")
ZERO = Decimal("0")
CACHE_TTL_S = 60

# Status da conciliação. Cor no front: OK verde · REVERTIDO âmbar · SEM_* cinza · o resto vermelho
OK, REVERTIDO, SEM_TX, SEM_BATCHES = "OK", "REVERTIDO", "SEM_TX", "SEM_BATCHES"
CHARGEBACK, TX_INCOMPLETAS = "CHARGEBACK", "TX_INCOMPLETAS"
DIVERGENTE_VALOR, DIVERGENTE_TAXA, NET_INCONSISTENTE = "DIVERGENTE_VALOR", "DIVERGENTE_TAXA", "NET_INCONSISTENTE"
DIVERGENTE_INSTALLMENTS, COM_PENDENCIA = "DIVERGENTE_INSTALLMENTS", "COM_PENDENCIA"

# Ordem das transações na expansão: o dinheiro entra, depois o que a Eskolare desconta
_ORDEM_EVENTO = {"sale": 0, "commission-payable": 1, "anticipation-cost": 2, "chargeback": 3}


# --- regras (puras) ------------------------------------------------------------------------
def _dec(v: Any) -> Decimal:
    return ZERO if v is None else Decimal(str(v))


def _difere(a: Any, b: Any) -> bool:
    """Diferença acima de 1 centavo (arredondamento da Eskolare não é divergência)."""
    return abs(_dec(a) - _dec(b)) > TOLERANCIA


def recon_parcela(p: Mapping[str, Any]) -> str:
    """Status de UMA parcela. A primeira regra que casar vence (ordem = gravidade).

    `p`: valores gravados na parcela (gross/commission/anticipation/net_amount, batch_status) e os
    agregados das transações (n_tx, n_venda, n_comissao, n_chargeback, soma_venda/comissao/antecipacao).
    """
    if not p.get("n_tx") or not p.get("n_venda"):
        return SEM_TX                      # parcela sem a venda: nada a conferir (sync incompleto)
    if p.get("n_chargeback"):
        return CHARGEBACK                  # RN-15: o cliente contestou; revisar no CA, nunca automático
    if p.get("batch_status") == "REVERTED":
        return REVERTIDO                   # estorno legítimo: âmbar, não é erro
    if not p.get("n_comissao"):
        return TX_INCOMPLETAS              # toda venda tem comissão; sem ela o líquido estaria errado
    if _difere(p.get("gross_amount"), p.get("soma_venda")):
        return DIVERGENTE_VALOR
    if (_difere(p.get("commission_amount"), p.get("soma_comissao"))
            or _difere(p.get("anticipation_amount"), p.get("soma_antecipacao"))):
        return DIVERGENTE_TAXA             # taxa = comissão + antecipação (o que vai como `taxa` na baixa)
    esperado = _dec(p.get("gross_amount")) - _dec(p.get("commission_amount")) - _dec(p.get("anticipation_amount"))
    if _difere(p.get("net_amount"), esperado):
        return NET_INCONSISTENTE
    return OK


def recon_pagamento(installments: int | None, amount: Any, parcelas: list[Mapping[str, Any]]) -> str:
    """Status do pagamento a partir das parcelas já classificadas (`recon_status` em cada uma)."""
    if not parcelas:
        return SEM_BATCHES                 # autorizado, mas a Eskolare ainda não gerou transações
    if len(parcelas) != (installments or 1):
        return DIVERGENTE_INSTALLMENTS
    if _difere(sum((_dec(p.get("gross_amount")) for p in parcelas), ZERO), amount):
        return DIVERGENTE_VALOR
    if all(p.get("batch_status") == "REVERTED" for p in parcelas):
        return REVERTIDO                   # tudo estornado: âmbar, não é erro
    if any(p["recon_status"] not in (OK, REVERTIDO) for p in parcelas):
        return COM_PENDENCIA               # o cabeçalho não pode ficar verde com uma linha vermelha
    return OK


# --- ciclo de vida no Conta Azul (derivado, nunca gravado) --------------------------------------
CA_IGNORADO, CA_VERIFICAR, CA_ERRO, CA_ENVIANDO = "IGNORADO", "VERIFICAR", "ERRO", "ENVIANDO"
CA_BAIXADO, CA_EM_ABERTO, CA_NAO_ENVIADO = "BAIXADO", "EM_ABERTO", "NAO_ENVIADO"
ACAO_ENVIAR, ACAO_BAIXAR, ACAO_REENVIAR = "enviar", "baixar", "reenviar"
STATUS_SACADO = ("WITHDRAWN", "COMPLETED")   # RN-02: só o dinheiro que caiu na conta da escola


def ca_status_parcela(p: Mapping[str, Any], pg: Mapping[str, Any], ambiente: str) -> tuple[str, str | None, str | None]:
    """(estado no CA, motivo para o tooltip, ação permitida) de UMA parcela. A primeira regra que casar vence.

    Precedência: IGNORADO > VERIFICAR > ERRO > ENVIANDO > BAIXADO > EM_ABERTO > NAO_ENVIADO.
    `p`: parcela (status_envio da baixa, baixa, job mais recente). `pg`: pagamento (status_envio da entrada).
    """
    parcela_envio, pagamento_envio = p.get("status_envio"), pg.get("status_envio")
    motivo = p.get("mensagem_erro") or pg.get("mensagem_erro")
    if "IGNORADO" in (parcela_envio, pagamento_envio):
        return CA_IGNORADO, motivo, None                  # RN-09 / estorno antes da baixa: nada a fazer no CA
    if "VERIFICAR_MANUAL" in (parcela_envio, pagamento_envio):
        return CA_VERIFICAR, motivo, None                 # RN-15 (chargeback), RN-04: decisão humana, sem botão
    if "ERRO" in (parcela_envio, pagamento_envio):
        return CA_ERRO, motivo or p.get("job_erro"), ACAO_REENVIAR
    if pagamento_envio == "ENVIANDO" or p.get("job_status") in ("PENDING", "RUNNING"):
        # Job reagendado depois de falha temporária ainda é "enviando": mostra o último erro
        return CA_ENVIANDO, p.get("job_erro") if p.get("job_status") == "PENDING" else None, None
    if p.get("conta_azul_baixa_id") and p.get("conta_azul_ambiente") in (None, ambiente):
        return CA_BAIXADO, f"Baixa {p['conta_azul_baixa_id']}", None
    if pagamento_envio == "ENVIADO":
        # Baixa manual só do que a Eskolare já sacou (RN-02): pendente/disponível ainda não liquidou
        sacada = p.get("batch_status") in STATUS_SACADO and not p.get("n_chargeback")
        return CA_EM_ABERTO, motivo, ACAO_BAIXAR if sacada else None
    # Não enviado: só pagamento autorizado e parcela não estornada viram entrada (RN-01, RN-09)
    if pg.get("envio_bloqueado"):   # o envio recusaria (mesma regra do envio): motivo no lugar do botão
        return CA_NAO_ENVIADO, pg["envio_bloqueado"], None
    pode_enviar = pg.get("status") == "authorized" and p.get("batch_status") != "REVERTED"
    return CA_NAO_ENVIADO, motivo, ACAO_ENVIAR if pode_enviar else None


# --- cache em memória (sem Redis) ------------------------------------------------------------
# --- estado consolidado: a coluna "Situação / Próximo passo" (SPEC_UI_CONCILIACAO §2.3) ----------
# Uma fonte só: junta Eskolare (batch_status), Conta Azul (ca_status/ca_acao) e valores (recon_status).
# A ordem desta tupla é a PRIORIDADE da tela: problemas e ações primeiro, concluídos por último.
ESTADOS = ("VERIFICAR", "APAGADA", "ERRO_CA", "DIVERGENTE", "PRONTO_BAIXA", "PRONTO_ENVIO", "PROCESSANDO",
           "BLOQUEADO", "AGUARDANDO_SAQUE", "AGUARDANDO_LIBERACAO", "ESTORNADO", "CONCLUIDO")
PRIORIDADE = {e: i for i, e in enumerate(ESTADOS)}
_RECON_DIVERGENTE = (DIVERGENTE_VALOR, DIVERGENTE_TAXA, NET_INCONSISTENTE, TX_INCOMPLETAS)
# Baixa recusada porque a parcela sumiu do CA (404 do worker ou o diagnóstico do Reenviar, RN-17)
_SINAIS_APAGADA = ("apagada no conta azul", "http 404", "parcela não encontrada")


def estado_parcela(p: Mapping[str, Any]) -> str:
    """Estado consolidado de uma parcela já classificada (recon_status, ca_status, ca_acao, ca_motivo)."""
    ca, recon = p.get("ca_status"), p.get("recon_status")
    if recon == CHARGEBACK or ca == CA_VERIFICAR:           # RN-15: decisão humana no CA
        return "VERIFICAR"
    if ca == CA_ERRO:
        motivo = (p.get("ca_motivo") or "").lower()
        return "APAGADA" if any(s in motivo for s in _SINAIS_APAGADA) else "ERRO_CA"
    if recon in _RECON_DIVERGENTE:                          # valores não batem: conferir antes de qualquer ação
        return "DIVERGENTE"
    if p.get("batch_status") == "REVERTED" or ca == CA_IGNORADO:
        return "ESTORNADO"
    if ca == CA_ENVIANDO:
        return "PROCESSANDO"
    if ca == CA_BAIXADO:
        return "CONCLUIDO"
    if p.get("ca_acao") == ACAO_BAIXAR:                     # sacada + entrada criada (RN-02)
        return "PRONTO_BAIXA"
    if p.get("ca_acao") == ACAO_ENVIAR:                     # entrada ainda não existe; vale em qualquer status
        return "PRONTO_ENVIO"
    if ca == CA_NAO_ENVIADO and p.get("ca_motivo"):         # o envio recusaria (envio_bloqueado)
        return "BLOQUEADO"
    if p.get("batch_status") == "AVAILABLE":
        return "AGUARDANDO_SAQUE"
    return "AGUARDANDO_LIBERACAO"


T = TypeVar("T")
_cache: dict[tuple, tuple[float, Any]] = {}
_trava = threading.Lock()


def _em_cache(chave: tuple, calcular: Callable[[], T]) -> T:
    """60 s por chave. O sync de transações e a fila de baixas limpam ao terminar (limpar_cache)."""
    agora = time.monotonic()
    with _trava:
        achado = _cache.get(chave)
        if achado and agora - achado[0] < CACHE_TTL_S:
            return achado[1]
    valor = calcular()
    with _trava:
        _cache[chave] = (agora, valor)
    return valor


# A lista inteira é o que pesa (a transferência do Supabase leva segundos; a query, ~20 ms).
# Por isso ela tem stale-while-revalidate: passados 60 s, devolve a anterior na hora e recalcula
# em segundo plano. Só depois de invalidar de verdade (sync de transações) a tela espera o cálculo.
_base: dict[str, Any] = {"valor": None, "em": 0.0, "valido": False, "geracao": 0}
_calculando = threading.Lock()   # um cálculo por vez: quem chega durante ele espera o resultado


def _base_fresca() -> bool:
    return _base["valido"] and time.monotonic() - _base["em"] < CACHE_TTL_S


def _recalcular_base(calcular: Callable[[], list[dict]]) -> list[dict]:
    with _calculando:
        if _base_fresca():          # outra requisição acabou de calcular
            return _base["valor"]
        geracao = _base["geracao"]
        valor = calcular()
        with _trava:
            # Invalidado DURANTE o cálculo (o sync terminou no meio): não guardar dado de antes do sync
            if _base["geracao"] == geracao:
                _base.update(valor=valor, em=time.monotonic(), valido=True)
        return valor


def _base_em_cache(calcular: Callable[[], list[dict]]) -> list[dict]:
    if _base_fresca():
        return _base["valor"]
    if _base["valido"]:
        # Expirou só pelo tempo: devolve a anterior já e atualiza por trás (se ninguém estiver atualizando)
        if not _calculando.locked():
            threading.Thread(target=_recalcular_base, args=(calcular,), daemon=True, name="conciliacao-cache").start()
        return _base["valor"]
    return _recalcular_base(calcular)   # 1ª vez ou invalidado pelo sync: espera o dado novo


def limpar_cache(suave: bool = False) -> None:
    """Invalida a conciliação. `suave`: a próxima leitura ainda devolve a lista anterior e atualiza por
    trás (o worker de baixas chama a cada rodada; esperar segundos toda vez travaria a tela)."""
    with _trava:
        _cache.clear()
        if suave:
            _base["em"] = 0.0
        else:
            _base["valido"] = False
            _base["geracao"] += 1


# --- leitura ---------------------------------------------------------------------------------
# Duas queries para a tela inteira (sem N+1): pagamentos uma vez e parcelas sem repetir os dados
# do pagamento (o volume pesa mais que o banco: a query leva ~20 ms, a transferência é que demora).
# Universo: pagamentos com parcelas + autorizados sem parcelas. Cancelados/recusados/aguardando
# ficam fora: não há dinheiro a conciliar.
_SQL_PAGAMENTOS = text("""
    SELECT p.eskolare_uid::text AS payment_uid, p.code, p.order_number, p.amount, p.installments, p.date_paid,
           p.installment_amount, p.status, p.status_envio, p.mensagem_erro, p.order_uid,
           o.customer_name, o.date_created AS order_date,
           o.status AS order_status, o.status_envio AS order_envio, o.date_created >= :corte AS no_corte,
           -- Só os títulos dos produtos: o JSON `groups` inteiro (imagens, etc.) pesaria na transferência
           ARRAY(SELECT DISTINCT l->'product'->>'title'
                 FROM jsonb_array_elements(COALESCE(o.groups, '[]'::jsonb)) g,
                      jsonb_array_elements(COALESCE(g->'lines', '[]'::jsonb)) l
                 WHERE l->'product'->>'title' IS NOT NULL) AS itens
    FROM public.eskolare_payments p
    LEFT JOIN public.eskolare_orders o ON o.eskolare_uid = p.order_uid
    WHERE p.status = 'authorized' OR EXISTS (SELECT 1 FROM public.eskolare_batches b WHERE b.payment_uid = p.eskolare_uid)
    ORDER BY p.date_paid DESC NULLS LAST, p.code
""")

_SQL_PARCELAS = text("""
    WITH tx AS (
        SELECT batch_uid, installment,
               COUNT(*) AS n_tx,
               COUNT(*) FILTER (WHERE event = 'sale') AS n_venda,
               COUNT(*) FILTER (WHERE event = 'commission-payable') AS n_comissao,
               COUNT(*) FILTER (WHERE event = 'chargeback') AS n_chargeback,
               SUM(amount) FILTER (WHERE event = 'sale') AS soma_venda,
               SUM(amount) FILTER (WHERE event = 'commission-payable') AS soma_comissao,
               SUM(amount) FILTER (WHERE event = 'anticipation-cost') AS soma_antecipacao
        FROM public.eskolare_transactions
        WHERE batch_uid IS NOT NULL
        GROUP BY batch_uid, installment
    )
    SELECT b.payment_uid::text AS payment_uid, b.eskolare_uid::text AS batch_uid, b.installment, b.batch_number,
           b.batch_status, b.gross_amount, b.commission_amount, b.anticipation_amount, b.net_amount,
           b.conta_azul_baixa_id, b.conta_azul_ambiente, b.status_envio, b.mensagem_erro, b.data_saque,
           b.withdrawal_code, b.data_liquidacao,
           j.id AS job_id, j.status AS job_status, j.ultimo_erro AS job_erro,
           tx.n_tx, tx.n_venda, tx.n_comissao, tx.n_chargeback, tx.soma_venda, tx.soma_comissao, tx.soma_antecipacao
    FROM public.eskolare_batches b
    -- o batch é o pagamento inteiro: juntar também pela parcela, senão mistura as transações
    LEFT JOIN tx ON tx.batch_uid = b.eskolare_uid AND tx.installment = b.installment
    -- job de baixa mais recente desta parcela, na conta do CA atual (teste e produção são contas diferentes)
    LEFT JOIN LATERAL (
        SELECT id, status, ultimo_erro FROM public.outbox_jobs
        WHERE batch_id = b.id AND ambiente = :ambiente ORDER BY id DESC LIMIT 1
    ) j ON TRUE
    ORDER BY b.installment
""")

# O que vai para o front em cada parcela (os agregados das transações só servem para classificar)
_CAMPOS_PARCELA = ("batch_uid", "installment", "batch_number", "batch_status", "gross_amount", "commission_amount",
                   "anticipation_amount", "net_amount", "conta_azul_baixa_id", "data_saque",
                   "withdrawal_code", "data_liquidacao")


def envio_bloqueado(pg: Mapping[str, Any]) -> str | None:
    """Por que o envio recusaria este pagamento ainda não enviado (None = pode ir ou já foi).

    É a MESMA função do envio (sync._motivo_pulado): a tela nunca oferece um [Enviar] que vai ser recusado.
    """
    if pg.get("status_envio") not in (None, "PENDENTE_ENVIO", "ERRO") or "order_status" not in pg:
        return None
    from app.services.conta_azul.sync import _motivo_pulado   # aqui: sync → baixas.fila → este módulo
    return _motivo_pulado({**pg, "no_corte": bool(pg.get("no_corte"))})


_INTERNOS_PAGAMENTO = ("status", "status_envio", "mensagem_erro", "order_uid", "order_status", "order_envio", "no_corte")


def montar_pagamentos(pagamentos: Iterable[Mapping[str, Any]], parcelas: Iterable[Mapping[str, Any]],
                      ambiente: str = "") -> list[dict]:
    """Pagamentos + parcelas → pagamentos com as parcelas dentro, já classificados (ordem dos pagamentos mantida)."""
    por_uid = {p["payment_uid"]: {**p, "parcelas": []} for p in pagamentos}
    for pg in por_uid.values():
        pg["envio_bloqueado"] = envio_bloqueado(pg)
        pg["itens"] = list(pg.get("itens") or [])
    for r in parcelas:
        pg = por_uid.get(r["payment_uid"])
        if pg is None:
            continue   # parcela de pagamento fora do universo (ou ainda não sincronizado)
        parcela = {k: r.get(k) for k in _CAMPOS_PARCELA}
        parcela["recon_status"] = recon_parcela(r)
        parcela["ca_status"], parcela["ca_motivo"], parcela["ca_acao"] = ca_status_parcela(r, pg, ambiente)
        parcela["job_id"] = r.get("job_id")
        parcela["estado"] = estado_parcela(parcela)
        pg["parcelas"].append(parcela)
    for pg in por_uid.values():
        pg["recon_status"] = recon_pagamento(pg["installments"], pg["amount"], pg["parcelas"])
        # [Enviar pedido] no cabeçalho: o envio é do pagamento inteiro (1 entrada com N parcelas, RN-03)
        sem_parcelas = not pg["parcelas"] and pg.get("status") == "authorized" \
            and pg.get("status_envio") in (None, "PENDENTE_ENVIO", "ERRO") and not pg["envio_bloqueado"]
        pg["pode_enviar"] = sem_parcelas or any(p["ca_acao"] == ACAO_ENVIAR for p in pg["parcelas"])
        # Linha de progresso do cabeçalho e a ordem da lista (a pior parcela decide)
        pg["progresso"] = dict(Counter(p["estado"] for p in pg["parcelas"]))
        estados = [p["estado"] for p in pg["parcelas"]] or (["PRONTO_ENVIO"] if sem_parcelas else [])
        pg["prioridade"] = min((PRIORIDADE[e] for e in estados), default=len(ESTADOS))
        for campo in _INTERNOS_PAGAMENTO:   # internos: a linha já mostra o ca_status
            pg.pop(campo, None)
    return list(por_uid.values())


def _todos() -> list[dict]:
    ambiente = get_settings().env

    def calcular() -> list[dict]:
        with SessionLocal() as s:
            pagamentos = s.execute(_SQL_PAGAMENTOS, {"corte": get_settings().data_corte}).mappings().all()
            parcelas = s.execute(_SQL_PARCELAS, {"ambiente": ambiente}).mappings().all()
        return montar_pagamentos(pagamentos, parcelas, ambiente)
    return _base_em_cache(calcular)


def filtrar(pagamentos: list[dict], busca: str | None, recon_status: list[str] | None,
            batch_status: list[str] | None, ca_status: list[str] | None = None,
            estado: list[str] | None = None) -> tuple[list[dict], Counter]:
    """Aplica busca e filtros. KPIs contam ANTES do filtro de recon_status (os números são o filtro).

    `ca_status`: pagamentos com ALGUMA parcela nesse estado do Conta Azul (ex.: achar todo ERRO).
    """
    termo = (busca or "").strip().lower()

    def casa_busca(pg: dict) -> bool:
        campos = [pg["code"], pg["order_number"], pg.get("customer_name"), *pg.get("itens", ()),
                  *(p["batch_number"] for p in pg["parcelas"])]
        return not termo or any(termo in (c or "").lower() for c in campos)

    def casa_batch(pg: dict) -> bool:
        return not batch_status or any(p["batch_status"] in batch_status for p in pg["parcelas"])

    def casa_ca(pg: dict) -> bool:
        return not ca_status or any(p["ca_status"] in ca_status for p in pg["parcelas"])

    def casa_estado(pg: dict) -> bool:   # pagamentos com ALGUMA parcela no estado (o número da faixa é por parcela)
        return not estado or any(p["estado"] in estado for p in pg["parcelas"])

    base = [pg for pg in pagamentos if casa_busca(pg) and casa_batch(pg) and casa_ca(pg) and casa_estado(pg)]
    kpis = Counter(pg["recon_status"] for pg in base)
    if recon_status:
        # Vale o status do pagamento OU de alguma parcela (ex.: achar todo CHARGEBACK)
        base = [pg for pg in base
                if pg["recon_status"] in recon_status or any(p["recon_status"] in recon_status for p in pg["parcelas"])]
    return base, kpis


def listar(busca: str | None = None, recon_status: list[str] | None = None, batch_status: list[str] | None = None,
           offset: int = 0, limit: int = 50, ca_status: list[str] | None = None,
           estado: list[str] | None = None) -> dict:
    """Página de PAGAMENTOS (cada um com todas as parcelas): um pagamento nunca fica dividido entre páginas.

    Ordem: prioridade (problemas e ações primeiro, concluídos por último) e, dentro dela, os mais recentes.
    `kpis_estado`: PARCELAS por estado consolidado, contadas antes do filtro `estado` (a faixa é o filtro).
    `kpis_ca`: idem por estado no Conta Azul (deep links `?ca=` antigos).
    """
    todos = _todos()
    achados, kpis = filtrar(todos, busca, recon_status, batch_status, ca_status, estado)
    sem_estado, _ = filtrar(todos, busca, recon_status, batch_status, ca_status)
    sem_ca, _ = filtrar(todos, busca, recon_status, batch_status, None, estado)
    kpis_estado = Counter(p["estado"] for pg in sem_estado for p in pg["parcelas"])
    kpis_ca = Counter(p["ca_status"] for pg in sem_ca for p in pg["parcelas"])
    achados = sorted(achados, key=lambda pg: pg["prioridade"])   # estável: mantém a data (mais recente) dentro
    return {"results": achados[offset:offset + limit], "total": len(achados),
            "kpis": dict(kpis), "total_sem_filtro": sum(kpis.values()),
            "kpis_estado": dict(kpis_estado), "total_parcelas": sum(kpis_estado.values()),
            "kpis_ca": dict(kpis_ca)}


def _entrada_ca(entradas: list | None, payment_uid: str) -> dict | None:
    """Entrada deste pagamento no Conta Azul (o JSON do pedido tem as de todos os pagamentos)."""
    minhas = [e for e in entradas or [] if e.get("payment_uid") == payment_uid]
    if not minhas:
        return None
    return {"evento_id": minhas[0].get("evento_id"), "parcelas": len(minhas)}


def contexto_pagamento(code: str) -> dict | None:
    """Painel lateral: cliente, itens do pedido (alunos e produtos), forma, datas, divergência e Conta Azul.

    Só aqui vem o `groups` inteiro do pedido (1 pedido; na lista seria pesado demais).
    """
    def calcular() -> dict | None:
        with SessionLocal() as s:
            r = s.execute(text("""
                SELECT p.eskolare_uid::text AS payment_uid, p.code, p.order_number, p.amount, p.installments,
                       p.payment_method, p.date_paid, p.due_date, p.status, p.status_envio, p.mensagem_erro, p.order_uid,
                       o.customer_name, o.customer_cpf, o.customer_email, o.groups,
                       o.date_created AS order_date, o.status AS order_status, o.status_envio AS order_envio,
                       o.date_created >= :corte AS no_corte, o.conta_azul_parcelas,
                       COALESCE(SUM(b.gross_amount), 0) AS soma_bruto, COALESCE(SUM(b.net_amount), 0) AS soma_liquido,
                       COUNT(b.id) AS n_parcelas
                FROM public.eskolare_payments p
                LEFT JOIN public.eskolare_orders o ON o.eskolare_uid = p.order_uid
                LEFT JOIN public.eskolare_batches b ON b.payment_uid = p.eskolare_uid
                WHERE p.code = :code
                GROUP BY p.id, o.id
                LIMIT 1
            """), {"code": code, "corte": get_settings().data_corte}).mappings().first()
        if r is None:
            return None
        d = dict(r)
        # O número cru; o front decide mostrar ±0,01 como ok
        d["divergencia_valor"] = _dec(d["soma_bruto"]) - _dec(d["amount"])
        d["envio_bloqueado"] = envio_bloqueado(d)
        d["entrada_ca"] = _entrada_ca(d.pop("conta_azul_parcelas", None), d["payment_uid"])
        d["groups"] = d.get("groups") or []
        for campo in ("order_uid", "order_envio", "no_corte"):
            d.pop(campo, None)
        return d
    return _em_cache(("pagamento", code), calcular)


def transacoes_parcelas(batch_uid: str, installments: list[int]) -> dict[int, list[dict]]:
    """Transações de várias parcelas do mesmo batch (expansão de um grupo), numa query só.

    Nunca cartão nem conta bancária: o sync não grava.
    """
    chave = tuple(sorted(set(installments)))

    def calcular() -> dict[int, list[dict]]:
        with SessionLocal() as s:
            rows = s.execute(text("""
                SELECT installment, eskolare_uid::text AS eskolare_uid, event, type, amount, status, date,
                       withdrawal_code, withdrawal_date
                FROM public.eskolare_transactions
                WHERE batch_uid = CAST(:b AS uuid) AND installment = ANY(:i)
                ORDER BY date NULLS LAST
            """), {"b": batch_uid, "i": list(chave)}).mappings().all()
        por_parcela: dict[int, list[dict]] = {i: [] for i in chave}
        for r in rows:
            d = dict(r)
            por_parcela.setdefault(d.pop("installment"), []).append(d)
        # sorted é estável: dentro do mesmo evento, mantém a ordem por data do SQL
        return {i: sorted(txs, key=lambda t: _ORDEM_EVENTO.get(t["event"], 9)) for i, txs in por_parcela.items()}
    return _em_cache(("transacoes", batch_uid, chave), calcular)


def transacoes_parcela(batch_uid: str, installment: int) -> list[dict]:
    """Transações de uma parcela (rota antiga, mantida para compatibilidade)."""
    return transacoes_parcelas(batch_uid, [installment])[installment]
