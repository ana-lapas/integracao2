"""Cron da conciliação Eskolare → Conta Azul (spec: SPEC_CRON_CONCILIACAO.md).

`python -m app.cron.conciliacao` (Railway: `timeout 1800 python -m app.cron.conciliacao`, `0 9,21 * * *`).

Pipeline, sempre nesta ordem; uma etapa que falha não impede as seguintes:
  1-4. sincroniza customers, orders, payments e transactions da Eskolare
  5.   envia ao CA os pagamentos elegíveis (o MESMO envio do botão "Enviar": RN-01, identidade, RN-10, RN-13)
  6.   enfileira as baixas das parcelas sacadas (fila.reavaliar) e devolve à fila as falhas temporárias
  7.   drena a fila de baixas (o mesmo worker.processar_job), salvo WORKER_MODE=continuous

Nada aqui reimplementa regra: cada etapa chama a função que a tela/rota já usa. O cron só
acrescenta trava, prazo, registro em `cron_runs` e limpeza de memória.

Proteções: advisory lock (1 execução por vez), prazo global de 30 min (checado entre páginas),
limite por etapa, órfãos (RUNNING há mais de 35 min → FAILED) e retenção de 90 dias.
Exit code: 0 = OK/PARTIAL; 1 = FAILED ou prazo global estourado.
"""
from __future__ import annotations

import argparse
import gc
import json
import logging
import os
import re
import sys
import time
import tracemalloc
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError, OperationalError

from app.database import SessionLocal, engine

logger = logging.getLogger(__name__)

JOB = "conciliacao"
LOCK = "cron:conciliacao"          # hashtext próprio: não colide com o lock do envio ("conta_azul_sync")
ORFAO_APOS_MIN = 35                # > 30 min do timeout: um RUNNING mais velho que isso morreu
RETENCAO_DIAS = 90
DRENAR_LOTE = 20                   # jobs por rodada da etapa 7
DRENAR_MAX_RODADAS = 500           # teto de segurança além do prazo (nunca `while True`)
MAX_ERRO = 500                     # error_summary

OK, PARTIAL, FAILED, RUNNING, ERRO, PULADA = "OK", "PARTIAL", "FAILED", "RUNNING", "ERRO", "PULADA"


def _env_bool(nome: str, padrao: bool = True) -> bool:
    return os.getenv(nome, "true" if padrao else "false").strip().lower() not in ("false", "0", "off", "no")


def _redigir(msg: str) -> str:
    """Nunca gravar/logar segredo: tokens Bearer e senhas em URL de banco."""
    msg = re.sub(r"(?i)bearer\s+\S+", "Bearer ***", msg)
    return re.sub(r"://([^:/@\s]+):[^@\s]+@", r"://\1:***@", msg)[:MAX_ERRO]


def _mensagem(exc: BaseException) -> str:
    """Mensagem segura (a mesma que a tela mostra), sem stack trace nem segredo.

    Erros da Eskolare/banco: a mensagem dos syncs; erros do envio (envio manual em andamento,
    CA desconectado, conta não configurada): a mensagem do envio ao CA.
    """
    from app.integrations.eskolare.customer_sync import mensagem_erro as msg_sync
    from app.services.conta_azul.sync import mensagem_erro as msg_envio
    if not isinstance(exc, Exception):
        return type(exc).__name__
    texto = msg_sync(exc)
    if texto.startswith("Erro interno"):
        do_envio = msg_envio(exc)
        texto = texto if do_envio.startswith("Erro interno") else do_envio
    return _redigir(texto)


class PrazoEstourado(Exception):
    """O limite da etapa ou o prazo global acabou no meio da etapa."""


def prazo_maximo_s() -> float:
    """MAX_DURATION_SECONDS (padrão 1800 = 30 min, o mesmo do `timeout 1800` do Railway).
    CRON_DEADLINE_S continua aceito: é o nome antigo, já documentado."""
    return float(os.getenv("MAX_DURATION_SECONDS") or os.getenv("CRON_DEADLINE_S") or "1800")


def _deadline_excedido(fim: float, relogio: Callable[[], float] = time.monotonic) -> bool:
    """O prazo `fim` já passou? `fim` e o relógio são SEMPRE monotônicos: misturar com time.time()
    (relógio de parede, outra escala) daria "estourado" na hora. Toda checagem de prazo passa por aqui."""
    return relogio() >= fim


def no_railway() -> bool:
    """O Railway injeta estas variáveis em todo serviço; fora dele (docker exec, CLI local) elas não existem."""
    return any(os.getenv(v) for v in ("RAILWAY_ENVIRONMENT_NAME", "RAILWAY_PROJECT_ID", "RAILWAY_SERVICE_ID"))


# --- contexto da execução ------------------------------------------------------------------------
@dataclass
class Execucao:
    """Estado de UMA execução. `relogio` é injetável (testes simulam o prazo sem dormir)."""
    triggered_by: str = "cron"
    desde: date | None = None                 # etapa 5: só pagamentos criados desde esta data (aceite)
    somente_sacados: bool = False             # ... e com parcela sacada desde ela
    relogio: Callable[[], float] = time.monotonic
    prazo_s: float = field(default_factory=prazo_maximo_s)
    run_id: int | None = None
    prazo_global_estourado: bool = False
    _fim: float = 0.0

    def comecar(self) -> None:
        self._fim = self.relogio() + self.prazo_s

    def restante(self) -> float:
        return self._fim - self.relogio()

    def estourou(self) -> bool:
        return _deadline_excedido(self._fim, self.relogio)


@dataclass(frozen=True)
class Etapa:
    nome: str
    limite_s: float
    rodar: Callable[[Execucao, Callable[[], bool]], Iterator[dict] | dict]


# --- etapas (cada uma chama a função que já existe) ------------------------------------------------
def _sync_customers(_ex: Execucao, _parar: Callable[[], bool]) -> Iterator[dict]:
    from app.integrations.eskolare import customer_sync
    return customer_sync._sync_eventos()


def _sync_orders(_ex: Execucao, _parar: Callable[[], bool]) -> Iterator[dict]:
    from app.integrations.eskolare import order_sync
    return order_sync._sync_eventos()


def _sync_payments(_ex: Execucao, _parar: Callable[[], bool]) -> Iterator[dict]:
    from app.integrations.eskolare import payment_sync
    return payment_sync._sync_eventos()


def _sync_transactions(_ex: Execucao, _parar: Callable[[], bool]) -> Iterator[dict]:
    from app.integrations.eskolare import transactions
    return transactions._sync_eventos()


def pagamentos_desde(desde: date, somente_sacados: bool) -> list[dict]:
    """Etapa 5 restrita (aceite/lote controlado): pagamentos autorizados criados desde `desde`.

    `somente_sacados`: só os que já têm parcela sacada (WITHDRAWN/COMPLETED) desde a mesma data.
    Traz também o que o pré-filtro precisa (situação do envio e e-mail do pedido) na MESMA query.
    """
    sacada = """AND EXISTS (SELECT 1 FROM public.eskolare_batches b WHERE b.payment_uid = p.eskolare_uid
                            AND b.batch_status IN ('WITHDRAWN', 'COMPLETED') AND b.data_saque >= :d)"""
    with SessionLocal() as s:
        rows = s.execute(text(f"""
            SELECT p.eskolare_uid::text AS uid, p.code, p.status_envio, o.eskolare_uid IS NOT NULL AS tem_pedido,
                   o.customer_email
            FROM public.eskolare_payments p LEFT JOIN public.eskolare_orders o ON o.eskolare_uid = p.order_uid
            WHERE p.status = 'authorized' AND p.date_created >= :d {sacada if somente_sacados else ""}
            ORDER BY p.date_created
        """), {"d": desde}).mappings().all()
    return [dict(r) for r in rows]


def separar_candidatos(candidatos: list[dict], identidades: dict[str, dict]) -> tuple[list[str], list[dict], int]:
    """(uids que vão ao envio, pulados, quantos aguardam identidade) — antes de chamar o envio.

    Só descarta o que o envio certamente recusaria, com a MESMA regra dele:
    - ENVIADO/IGNORADO: os mesmos motivos de sync._motivo_pulado (RN-09, RN-10);
    - pedido existe mas o cliente não tem identidade confirmada: RN-07, mesma chave de _Ctx.pessoa.
    O resto (pedido não sincronizado, não faturado, corte...) segue para o envio, que revalida e explica.
    """
    from app.services.conta_azul.sync import chave_identidade
    elegiveis, pulados, sem_identidade = [], [], 0
    for c in candidatos:
        codigo = c.get("code") or c["uid"]
        if c.get("status_envio") == "ENVIADO":
            pulados.append({"code": codigo, "motivo": "já enviado"})
        elif c.get("status_envio") == "IGNORADO":
            pulados.append({"code": codigo, "motivo": "ignorado"})
        elif c.get("tem_pedido") and chave_identidade(c.get("customer_email")) not in identidades:
            sem_identidade += 1
            pulados.append({"code": codigo, "motivo": "identidade do cliente não confirmada"})
        else:
            elegiveis.append(c["uid"])
    return elegiveis, pulados, sem_identidade


def _somar_pre_filtro(eventos: Iterator[dict], pulados: list[dict], sem_identidade: int, candidatos: int) -> Iterator[dict]:
    """Repassa os eventos do envio somando, no `done`, o que o pré-filtro já tinha descartado."""
    for evento in eventos:
        if evento.get("status") == "done":
            evento = {**evento, "candidatos": candidatos, "pulados": pulados + list(evento.get("pulados") or []),
                      "aguardando_identidade": sem_identidade + int(evento.get("aguardando_identidade") or 0)}
        yield evento


def _enviar_pagamentos(ex: Execucao, _parar: Callable[[], bool]) -> Iterator[dict]:
    """O mesmo envio do botão. Sem filtro = todos os elegíveis (= sync_conta_azul); com filtro = caminho do botão.

    Com filtro, o pré-filtro tira antes os já enviados e os sem identidade: com 0 elegíveis o envio nem é
    chamado (sem token do CA, sem lock, sem reavaliar baixas de quem não mudou).
    """
    from app.services import identidade
    from app.services.conta_azul import sync as envio
    if ex.desde is None:
        return envio._sync_eventos()
    candidatos = pagamentos_desde(ex.desde, ex.somente_sacados)
    uids, pulados, sem_identidade = separar_candidatos(candidatos, identidade.carregar_para_envio() if candidatos else {})
    logger.info("[cron] cron_run_id=%s step=enviar_pagamentos filtro desde=%s sacados=%s candidatos=%d elegiveis=%d "
                "ja_enviados_ou_ignorados=%d aguardando_identidade=%d", ex.run_id, ex.desde, ex.somente_sacados,
                len(candidatos), len(uids), len(pulados) - sem_identidade, sem_identidade)
    if not uids:
        return iter([{"status": "done", "total": 0, "inseridos": 0, "candidatos": len(candidatos),
                      "pulados": pulados, "aguardando_identidade": sem_identidade}])
    return _somar_pre_filtro(envio._sync_eventos(payment_uids=uids), pulados, sem_identidade, len(candidatos))


def _enfileirar_baixas(_ex: Execucao, _parar: Callable[[], bool]) -> dict:
    """Falhas temporárias voltam à fila (404/4xx não); depois a regra de sempre decide o que enfileirar."""
    from app.services.baixas import fila
    if not fila.schema_pronto():
        raise fila.SchemaDesatualizadoError(fila.MSG_SCHEMA)
    reenfileiradas = fila.reenfileirar_transitorios()
    return {"reenfileiradas": reenfileiradas, **fila.reavaliar()}


def _drenar_outbox(_ex: Execucao, parar: Callable[[], bool]) -> dict:
    """Processa a fila de baixas até esvaziar ou o tempo acabar. Seguro com o worker web junto (SKIP LOCKED)."""
    from app.services.baixas import worker
    from app.services.conta_azul.settings import get_settings
    if os.getenv("WORKER_MODE", "").strip().lower() == "continuous":
        return {"skipped": "worker contínuo"}      # o laço do serviço web já drena a cada minuto
    if get_settings().dry_run:
        return {"skipped": "simulação (CONTA_AZUL_DRY_RUN)"}
    total: Counter = Counter()
    for _ in range(DRENAR_MAX_RODADAS):
        if parar():
            raise PrazoEstourado("tempo esgotado drenando a fila de baixas")
        stats = worker.processar_fila(limite=DRENAR_LOTE)
        if not stats or "erro" in stats or "dry_run" in stats:
            if "erro" in stats:
                total["erro"] = stats["erro"]
            break   # nada vencido na fila (reagendados ficam para depois) ou config faltando
        total.update(stats)
    return dict(total)


ETAPAS: tuple[Etapa, ...] = (
    Etapa("sync_customers", 3 * 60, _sync_customers),
    Etapa("sync_orders", 5 * 60, _sync_orders),
    Etapa("sync_payments", 5 * 60, _sync_payments),
    Etapa("sync_transactions", 10 * 60, _sync_transactions),
    Etapa("enviar_pagamentos", 10 * 60, _enviar_pagamentos),
    Etapa("enfileirar_baixas", 3 * 60, _enfileirar_baixas),
    Etapa("drenar_outbox", 10 * 60, _drenar_outbox),
)


# --- execução de uma etapa -------------------------------------------------------------------------
def _contagens(final: dict) -> dict:
    """Resumo do `done` para o jsonb: listas viram contagem (ex.: `pulados`), mais 3 exemplos."""
    out: dict[str, Any] = {}
    for k, v in final.items():
        if k == "status":
            continue
        if isinstance(v, list) and k.endswith("_exemplos"):   # já é amostra (ex.: baixas_verificar_exemplos)
            out[k] = v[:5]
        elif isinstance(v, list):
            out[k] = len(v)
            if v:
                out[f"{k}_exemplos"] = v[:3]
        elif isinstance(v, (int, float, str, bool)) or v is None:
            out[k] = v
    return out


def _consumir(eventos: Iterator[dict], parar: Callable[[], bool]) -> dict:
    """Consome o gerador do sync página a página, checando o prazo e liberando memória entre páginas."""
    final: dict = {}
    try:
        for evento in eventos:
            gc.collect()   # a página anterior (JSON da API) já foi gravada: libera antes da próxima
            if evento.get("status") == "error":
                raise RuntimeError(evento.get("message") or "erro no sync")
            if evento.get("status") == "done":
                final = evento
            elif parar():
                raise PrazoEstourado("tempo esgotado no meio da etapa")
    finally:
        close = getattr(eventos, "close", None)
        if close:
            close()   # dispara os `finally` do gerador (ex.: solta o lock do envio ao CA)
    return final


def _rodar_etapa(ex: Execucao, etapa: Etapa) -> dict:
    """Executa uma etapa e devolve o registro `{step, status, duration_ms, counts, error}`."""
    inicio = ex.relogio()
    fim_etapa = inicio + etapa.limite_s

    def parar() -> bool:
        if ex.estourou():
            ex.prazo_global_estourado = True
            return True
        return _deadline_excedido(fim_etapa, ex.relogio)

    registro: dict[str, Any] = {"step": etapa.nome, "status": OK, "counts": {}, "error": None}
    if ex.estourou():   # o prazo global acabou antes: não começa a etapa
        ex.prazo_global_estourado = True
        registro.update(status=PULADA, error="prazo global de execução esgotado")
    else:
        try:
            resultado = etapa.rodar(ex, parar)
            final = _consumir(resultado, parar) if not isinstance(resultado, dict) else resultado
            registro["counts"] = _contagens(final)
        except (OperationalError,) as exc:
            raise   # banco fora do ar: as próximas etapas também falhariam → FAILED
        except DBAPIError as exc:
            if exc.connection_invalidated:
                raise
            registro.update(status=ERRO, error=_mensagem(exc))
        except PrazoEstourado as exc:
            limite = (f"prazo global ({ex.prazo_s / 60:g} min)" if ex.prazo_global_estourado
                      else f"limite da etapa ({etapa.limite_s / 60:g} min)")
            registro.update(status=ERRO, error=f"{exc}: {limite}")
        except Exception as exc:   # falha da etapa: registra e segue para a próxima
            logger.exception("[cron] cron_run_id=%s step=%s falhou", ex.run_id, etapa.nome)
            registro.update(status=ERRO, error=_mensagem(exc))
    registro["duration_ms"] = int((ex.relogio() - inicio) * 1000)
    registro["peak_memory_mb"] = round(tracemalloc.get_traced_memory()[1] / 1024 ** 2, 1) if tracemalloc.is_tracing() else None
    gc.collect()
    logger.info("[cron] cron_run_id=%s step=%s status=%s duration_ms=%d counts=%s error=%s",
                ex.run_id, etapa.nome, registro["status"], registro["duration_ms"], registro["counts"], registro["error"])
    return registro


# --- cron_runs ------------------------------------------------------------------------------------
def _limpeza(conn: Connection) -> None:
    """Órfãos (processo morto no meio) viram FAILED; registros com mais de 90 dias saem."""
    orfaos = conn.execute(text(f"""
        UPDATE public.cron_runs SET status = 'FAILED', finished_at = NOW(),
               error_summary = COALESCE(error_summary, 'Execução interrompida (processo morreu ou timeout)')
        WHERE job_name = :j AND status = 'RUNNING' AND started_at < NOW() - INTERVAL '{ORFAO_APOS_MIN} minutes'
    """), {"j": JOB}).rowcount
    antigos = conn.execute(text(f"DELETE FROM public.cron_runs WHERE created_at < NOW() - INTERVAL '{RETENCAO_DIAS} days'")).rowcount
    conn.commit()
    if orfaos or antigos:
        logger.warning("[cron] %d execução(ões) órfã(s) → FAILED; %d registro(s) antigo(s) apagado(s)", orfaos, antigos)


def _abrir_run(conn: Connection, triggered_by: str) -> int:
    run_id = conn.execute(text("INSERT INTO public.cron_runs (job_name, status, triggered_by) VALUES (:j, 'RUNNING', :t) "
                               "RETURNING id"), {"j": JOB, "t": triggered_by}).scalar_one()
    conn.commit()
    return run_id


def _gravar_etapa(conn: Connection, run_id: int, registro: dict) -> None:
    """UPDATE parcial a cada etapa: o progresso fica no banco, não na memória."""
    conn.execute(text("UPDATE public.cron_runs SET steps = steps || CAST(:s AS jsonb) WHERE id = :id"),
                 {"s": json.dumps([registro], default=str, ensure_ascii=False), "id": run_id})
    conn.commit()


def _fechar_run(conn: Connection, run_id: int, status: str, duracao_ms: int, pico_mb: float | None, erro: str | None) -> None:
    conn.execute(text("""
        UPDATE public.cron_runs SET status = :st, finished_at = NOW(), duration_ms = :d,
               peak_memory_mb = :m, error_summary = :e
        WHERE id = :id
    """), {"st": status, "d": duracao_ms, "m": round(pico_mb) if pico_mb is not None else None,
           "e": _redigir(erro) if erro else None, "id": run_id})
    conn.commit()


# --- lock -----------------------------------------------------------------------------------------
def tentar_lock() -> Connection | None:
    """Conexão dedicada segurando o advisory lock (de sessão), ou None se outra execução já o tem."""
    conn = engine.connect()
    try:
        obtido = conn.execute(text("SELECT pg_try_advisory_lock(hashtext(:k))"), {"k": LOCK}).scalar()
        conn.commit()   # o lock é da sessão: sobrevive ao commit e não deixa "idle in transaction"
    except Exception:
        conn.close()
        raise
    if not obtido:
        conn.close()
        return None
    return conn


def _soltar_lock(conn: Connection) -> None:
    try:
        conn.execute(text("SELECT pg_advisory_unlock(hashtext(:k))"), {"k": LOCK})
        conn.commit()
    except Exception:   # conexão caiu: o Postgres solta o lock de sessão sozinho
        logger.warning("[cron] não deu para soltar o lock explicitamente (a conexão caiu?)")
    finally:
        conn.close()


# --- orquestrador ---------------------------------------------------------------------------------
def _log_inicio(ex: Execucao) -> None:
    """Diagnóstico de agendamento: quando começou (UTC), quem disparou, fuso do container e prazo.

    O schedule do Railway é em UTC (`0 9,21 * * *` = 06h/18h BRT). Um início fora desses horários com
    triggered_by=cron e railway=False é execução local; com railway=True, conferir o schedule.
    """
    fuso = datetime.now().astimezone().tzinfo
    logger.info("[cron] cron_run_id=%s iniciando started_at=%s triggered_by=%s railway=%s timezone=%s TZ=%s "
                "MAX_DURATION_SECONDS=%g", ex.run_id, datetime.now(timezone.utc).isoformat(timespec="seconds"),
                ex.triggered_by, no_railway(), fuso, os.getenv("TZ") or "-", ex.prazo_s)


def executar(triggered_by: str = "cron", *, desde: date | None = None, somente_sacados: bool = False,
             lock_conn: Connection | None = None, etapas: tuple[Etapa, ...] = ETAPAS,
             relogio: Callable[[], float] = time.monotonic) -> int:
    """Uma execução completa. Devolve o exit code (0 OK/PARTIAL, 1 FAILED ou prazo estourado).

    `lock_conn`: lock já obtido por quem chamou (endpoint manual, que precisa responder 409 na hora).
    """
    if not _env_bool("CRON_ENABLED"):   # kill switch: desliga sem mexer no schedule do Railway
        logger.warning("[cron] CRON_ENABLED=false: execução pulada")
        if lock_conn is not None:
            _soltar_lock(lock_conn)
        return 0
    conn = lock_conn or tentar_lock()
    if conn is None:
        logger.warning("[cron] já existe uma execução da conciliação em andamento; saindo")
        return 0

    ex = Execucao(triggered_by=triggered_by, desde=desde, somente_sacados=somente_sacados, relogio=relogio)
    status, primeiro_erro, pico = FAILED, None, None
    inicio = relogio()
    tracemalloc.start()
    try:
        _limpeza(conn)
        ex.run_id = _abrir_run(conn, triggered_by)
        ex.comecar()
        _log_inicio(ex)
        com_erro = False
        try:
            for etapa in etapas:
                registro = _rodar_etapa(ex, etapa)
                _gravar_etapa(conn, ex.run_id, registro)
                if registro["status"] != OK:
                    com_erro = True
                    primeiro_erro = primeiro_erro or f"{etapa.nome}: {registro['error']}"
            status = PARTIAL if com_erro else OK
        except (OperationalError, DBAPIError) as exc:   # banco caiu: aborta o resto
            logger.exception("[cron] cron_run_id=%s banco indisponível; execução abortada", ex.run_id)
            status, primeiro_erro = FAILED, primeiro_erro or f"banco indisponível: {_mensagem(exc)}"
        pico = tracemalloc.get_traced_memory()[1] / 1024 ** 2
        try:
            _fechar_run(conn, ex.run_id, status, int((relogio() - inicio) * 1000), pico, primeiro_erro)
        except Exception:
            logger.exception("[cron] cron_run_id=%s não foi possível gravar o fim (o próximo run marca como órfão)", ex.run_id)
            status = FAILED
    except Exception:
        logger.exception("[cron] falha antes do pipeline (banco?)")
        status = FAILED
    finally:
        _soltar_lock(conn)
        tracemalloc.stop()
        gc.collect()

    logger.info("[cron] cron_run_id=%s fim status=%s duration_ms=%d peak_memory_mb=%s",
                ex.run_id, status, int((relogio() - inicio) * 1000), round(pico, 1) if pico is not None else None)
    return 1 if status == FAILED or ex.prazo_global_estourado else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cron.conciliacao", description=__doc__.splitlines()[0])
    parser.add_argument("--desde", type=date.fromisoformat, help="etapa 5: só pagamentos criados desde AAAA-MM-DD")
    parser.add_argument("--somente-sacados", action="store_true", help="etapa 5: ... e com parcela sacada desde a mesma data")
    parser.add_argument("--manual", action="store_true", help="registra triggered_by='manual' (fora do Railway já é)")
    args = parser.parse_args(argv)
    if args.somente_sacados and not args.desde:
        parser.error("--somente-sacados exige --desde")
    # Fora do Railway é sempre gente rodando à mão: registrar "cron" confundiria o diagnóstico do agendamento
    disparo = "cron" if no_railway() and not args.manual else "manual"
    return executar(disparo, desde=args.desde, somente_sacados=args.somente_sacados)


if __name__ == "__main__":   # pragma: no cover
    from app.core.logging import setup_logging
    setup_logging()
    sys.exit(main())
