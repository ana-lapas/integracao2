"""Chamadas ao Conta Azul (contato, receita com N parcelas, baixa) + regras de montagem.

Migrado de `conta_azul_receitas_v1.py`, sem Streamlit, pandas nem o fluxo do Sophia.
Funções puras (montar_*, escolher_categoria, metodo_pagamento_ca) não fazem I/O
externo e são testadas isoladamente. Toda função que chamaria a API respeita
CONTA_AZUL_DRY_RUN: só loga o payload e devolve ids falsos.
"""
import calendar
import hashlib
import json
import logging
import time
import unicodedata
import uuid
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import httpx
from sqlalchemy import text

from app.database import SessionLocal
from app.integrations.eskolare.utils import decimal_ou_none
from .auth import _get_valid_access_token, _invalidar_cache_token
from .settings import get_settings, tabela

logger = logging.getLogger(__name__)

# Campo Grande (MS) está em UTC−4 fixo (sem horário de verão desde 2019).
# Offset fixo evita depender do pacote tzdata na imagem Docker.
TZ_ESCOLA = timezone(timedelta(hours=-4))
DESCRICAO_MAX = 200
RETRY_STATUS = {429, 500, 502, 503, 504}
MAX_RETRIES = 3
CENTAVO = Decimal("0.01")

METODOS_CA = {
    "pix": "PIX_PAGAMENTO_INSTANTANEO",
    "credit_card": "CARTAO_CREDITO",
    "billing_note": "BOLETO_BANCARIO",
}


class ContaAzulApiError(Exception):
    """Resposta não-2xx do CA (após os retries)."""

    def __init__(self, status_code: int, corpo: str, servico: str):
        super().__init__(f"Erro no Conta Azul ({servico}, HTTP {status_code}): {corpo[:500]}")
        self.status_code = status_code


class RespostaIncompletaError(Exception):
    """O CA criou a receita mas não devolveu todos os ids de parcela.

    A receita EXISTE no CA: quem captura deve marcar VERIFICAR_MANUAL (nunca reenviar).
    """

    def __init__(self, evento_id: str | None, msg: str):
        super().__init__(msg)
        self.evento_id = evento_id


def dry_run() -> bool:
    return get_settings().dry_run


def _fake_id(prefixo: str = "DRYRUN") -> str:
    return f"{prefixo}-{uuid.uuid4()}"


def _money(valor: Decimal) -> float:
    """Decimal → float com 2 casas, só na serialização para JSON."""
    return float(Decimal(valor).quantize(CENTAVO, ROUND_HALF_UP))


# --- log persistente de erro ---------------------------------------------------------
def _log_erro_ca(servico: str, status_code: int | None, resposta_erro: str, payload: Any = None) -> None:
    """Grava em conta_azul_log com sessão própria. Nunca levanta."""
    try:
        with SessionLocal() as s:
            s.execute(
                text("INSERT INTO conta_azul_log (servico, status_code, payload_enviado, resposta_erro) "
                     "VALUES (:s, :c, :p, :e)"),
                {"s": servico, "c": status_code, "p": json.dumps(payload, default=str, ensure_ascii=False),
                 "e": str(resposta_erro)[:4000]},
            )
            s.commit()
    except Exception:
        logger.exception("Falha ao gravar conta_azul_log")


# --- HTTP --------------------------------------------------------------------------------
_HTTP: httpx.Client | None = None


def _http() -> httpx.Client:
    """Cliente reutilizado (keep-alive). Os testes trocam por um com MockTransport."""
    global _HTTP
    if _HTTP is None:
        s = get_settings()
        _HTTP = httpx.Client(base_url=s.api_base_url, timeout=s.timeout_seconds)
    return _HTTP


def _request(method: str, path: str, *, servico: str, json_body: Any = None,
             params: dict | None = None) -> httpx.Response:
    """Chamada autenticada ao CA com retry.

    401 → invalida o cache do token e tenta 1× de novo (o token pode ter sido
    rotacionado por outro processo). 429/5xx/timeout → backoff 1 s, 2 s, 4 s.
    Falha final → conta_azul_log + ContaAzulApiError.
    """
    renovou = False
    tentativa = 0
    while True:
        token = _get_valid_access_token()
        try:
            resp = _http().request(method, path, json=json_body, params=params,
                                   headers={"Authorization": f"Bearer {token}"})
        except httpx.TransportError as exc:
            if tentativa < MAX_RETRIES:
                tentativa += 1
                logger.warning("[CA] %s %s falhou na rede (%s); retry %d", method, path, exc, tentativa)
                time.sleep(2 ** (tentativa - 1))
                continue
            _log_erro_ca(servico, None, f"Erro de rede: {exc}", json_body)
            raise
        if resp.status_code == 401 and not renovou:
            renovou = True
            _invalidar_cache_token()
            continue
        if resp.status_code in RETRY_STATUS and tentativa < MAX_RETRIES:
            tentativa += 1
            logger.warning("[CA] %s %s → %d; retry %d", method, path, resp.status_code, tentativa)
            time.sleep(2 ** (tentativa - 1))
            continue
        if not resp.is_success:
            logger.error("[CA] %s %s → %d: %s", method, path, resp.status_code, resp.text[:500])
            _log_erro_ca(servico, resp.status_code, resp.text, json_body)
            raise ContaAzulApiError(resp.status_code, resp.text, servico)
        return resp


def _itens(dados: Any) -> list:
    """A API devolve listas como `itens`, `items` ou lista crua, dependendo do endpoint."""
    if isinstance(dados, list):
        return dados
    if isinstance(dados, dict):
        return dados.get("itens") or dados.get("items") or []
    return []


# --- categoria -----------------------------------------------------------------------------
def _normalizar_chave(texto: str | None) -> str:
    """Sem acentos, maiúsculo, espaços simples."""
    if not texto:
        return ""
    nfkd = unicodedata.normalize("NFKD", texto)
    sem_acento = "".join(c for c in nfkd if not unicodedata.combining(c))
    return " ".join(sem_acento.strip().upper().split())


def _linhas(groups: list | None) -> list[dict]:
    return [l for g in (groups or []) for l in (g.get("lines") or []) if isinstance(l, dict)]


def _titulo(linha: dict) -> str:
    return ((linha.get("product") or {}).get("title") or "").strip()


def escolher_categoria(groups: list | None, padrao: str | None,
                       mapear: Callable[..., tuple[str | None, bool]]) -> tuple[str | None, bool]:
    """Regra do item mais caro: categoria do maior `line_total`. Sem linhas → (padrao, False).

    `mapear(titulo, uid, padrao)` → (categoria, mapeado); no sync é
    `categorias.obter_uuid_produto_eskolare`.
    """
    linhas = [l for l in _linhas(groups) if _titulo(l)]
    if not linhas:
        return padrao, False
    mais_cara = max(linhas, key=lambda l: decimal_ou_none(l.get("line_total")) or Decimal(0))
    return mapear(_titulo(mais_cara), mais_cara["product"].get("uid"), padrao)


# --- descrição ------------------------------------------------------------------------------
def montar_descricao(customer_name: str | None, order_number: str, groups: list | None) -> str:
    """`"{NOME} - {order_number} | {títulos, ...}"` com no máx. 200 chars.

    Títulos repetidos (mesmo produto para 2 alunos) aparecem 1×. Se não couber,
    remove títulos inteiros do fim e acrescenta " (+X itens)" — nunca corta palavra.
    """
    nome = (customer_name or "SEM NOME").strip().upper()
    titulos = list(dict.fromkeys(t for t in (_titulo(l) for l in _linhas(groups)) if t))
    prefixo = f"{nome} - {order_number}"
    if not titulos:
        return prefixo[:DESCRICAO_MAX]
    prefixo += " | "
    n = len(titulos)
    for k in range(n, -1, -1):
        resto = n - k
        sufixo = "" if not resto else f" (+{resto} {'item' if resto == 1 else 'itens'})"
        texto = prefixo + ", ".join(titulos[:k]) + sufixo
        if len(texto) <= DESCRICAO_MAX:
            return texto
    return prefixo.rstrip(" |")[:DESCRICAO_MAX]   # nome absurdamente longo


# --- parcelas ---------------------------------------------------------------------------------
def data_local(dt: datetime | date | None) -> date | None:
    """Data no fuso da escola (o CA trabalha com datas, não instantes)."""
    if dt is None:
        return None
    if isinstance(dt, datetime):
        dt = dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(TZ_ESCOLA).date()
    return dt


def _somar_meses(d: date, meses: int) -> date:
    """d + N meses; dia limitado ao fim do mês (31/01 + 1 → 28/02 ou 29/02)."""
    total = d.month - 1 + meses
    ano, mes = d.year + total // 12, total % 12 + 1
    return date(ano, mes, min(d.day, calendar.monthrange(ano, mes)[1]))


def montar_parcelas(valor: Decimal, installments: int | None, installment_amount: Decimal | None,
                    data_base: date) -> list[dict]:
    """N parcelas cuja soma é exatamente `valor`.

    Parcelas 1..N−1 = installment_amount; a última absorve a diferença de centavos.
    Sem installment_amount → divide igualmente. Vencimento i = data_base + (i−1) meses.
    """
    valor = Decimal(valor).quantize(CENTAVO, ROUND_HALF_UP)
    n = max(int(installments or 1), 1)
    base = (Decimal(installment_amount).quantize(CENTAVO, ROUND_HALF_UP)
            if installment_amount and n > 1 else (valor / n).quantize(CENTAVO, ROUND_HALF_UP))
    if base * (n - 1) >= valor:          # dado incoerente: volta à divisão igual
        base = (valor / n).quantize(CENTAVO, ROUND_HALF_UP)
    parcelas = []
    for i in range(1, n + 1):
        v = base if i < n else valor - base * (n - 1)
        parcelas.append({"numero": i, "total_parcelas": n,
                         "vencimento": _somar_meses(data_base, i - 1), "valor": v})
    return parcelas


def metodo_pagamento_ca(payment_method: dict | None) -> str | None:
    """`payment_method.group` da Eskolare → enum do CA. Sem método → None."""
    if not payment_method:
        return None
    return METODOS_CA.get((payment_method.get("group") or "").lower(), "OUTRO")


# --- contato -----------------------------------------------------------------------------------
def _formatar_documento(cpf: str | None) -> dict:
    """CPF/CNPJ com a máscara exigida pelo CA; vazio/inválido → {}."""
    numeros = "".join(c for c in str(cpf or "") if c.isdigit())
    if len(numeros) > 11 and numeros.startswith("000"):
        numeros = numeros[-11:]
    if len(numeros) == 11 and numeros != "0" * 11:
        return {"cpf": f"{numeros[:3]}.{numeros[3:6]}.{numeros[6:9]}-{numeros[9:]}"}
    if len(numeros) == 14 and numeros != "0" * 14:
        return {"cnpj": f"{numeros[:2]}.{numeros[2:5]}.{numeros[5:8]}/{numeros[8:12]}-{numeros[12:]}",
                "tipo_pessoa": "Jurídica"}
    return {}


def obter_ou_criar_contato(nome: str, cpf: str | None = None) -> str:
    """UUID do cliente no CA: cache local → busca por nome na API → cria.

    Match sempre por NOME (nunca por CPF). Na busca, só aceita nome idêntico
    (normalizado): o 1º resultado de uma busca parcial pode ser outra pessoa.
    CPF vai só na criação; se o CA recusar o documento, recria sem ele.
    """
    nome_limpo = (nome or "").strip().upper()
    if not nome_limpo:
        raise ValueError("Pedido sem nome de cliente.")

    with SessionLocal() as s:
        row = s.execute(text(f"SELECT contato_uuid FROM {tabela('conta_azul_contato')} WHERE nome = :n"),
                        {"n": nome_limpo}).first()
    if row:
        return row.contato_uuid
    if dry_run():
        return f"DRYRUN-CONTATO-{hashlib.sha1(nome_limpo.encode()).hexdigest()[:10]}"

    busca = _request("GET", "/v1/pessoas", servico="buscar_contato",
                     params={"busca": nome_limpo, "tipo_perfil": "Cliente", "tamanho_pagina": 10})
    alvo = _normalizar_chave(nome_limpo)
    contato_uuid = next((p.get("id") for p in _itens(busca.json())
                         if _normalizar_chave(p.get("nome")) == alvo and p.get("id")), None)

    if not contato_uuid:
        payload = {"nome": nome_limpo, "tipo_pessoa": "Física", "perfis": [{"tipo_perfil": "Cliente"}],
                   **_formatar_documento(cpf)}
        try:
            resp = _request("POST", "/v1/pessoas", servico="criar_contato", json_body=payload)
        except ContaAzulApiError as exc:
            if exc.status_code != 400 or not ({"cpf", "cnpj"} & payload.keys()):
                raise
            logger.warning("CA recusou o documento de %s; criando sem documento", nome_limpo)
            payload = {k: v for k, v in payload.items() if k not in ("cpf", "cnpj")} | {"tipo_pessoa": "Física"}
            resp = _request("POST", "/v1/pessoas", servico="criar_contato", json_body=payload)
        contato_uuid = resp.json().get("id")

    if not contato_uuid:
        raise ValueError(f"Conta Azul não retornou id para o contato '{nome_limpo}'.")
    with SessionLocal() as s:
        s.execute(text(f"INSERT INTO {tabela('conta_azul_contato')} (nome, contato_uuid) VALUES (:n, :u) "
                       "ON CONFLICT (nome) DO NOTHING"), {"n": nome_limpo, "u": contato_uuid})
        s.commit()
    return contato_uuid


# --- receita ---------------------------------------------------------------------------------
def criar_evento_financeiro(*, data_competencia: date, valor: Decimal, descricao: str, desc_parcela: str,
                            observacao: str, id_cliente: str, conta_id: str, categoria_id: str,
                            parcelas: list[dict], metodo: str | None) -> tuple[str, list[str]]:
    """Cria 1 conta a receber com N parcelas num único POST. Retorna (evento_id, [parcela_ids]).

    `parcelas` vem de `montar_parcelas`. A descrição de cada parcela é
    "Parcela {i}/{N} - {desc_parcela}". Não faz baixa.
    """
    if not conta_id:
        raise ValueError("Configure a conta financeira padrão (conta_azul_config) antes de enviar receitas.")
    if not categoria_id:
        raise ValueError("Nenhuma categoria encontrada (nem a padrão do conta_azul_config).")

    itens = []
    for p in parcelas:
        item = {
            "descricao": f"Parcela {p['numero']}/{p['total_parcelas']} - {desc_parcela}",
            "data_vencimento": p["vencimento"].isoformat(),
            "nota": observacao,
            "conta_financeira": conta_id,
            "detalhe_valor": {"valor_bruto": _money(p["valor"]), "multa": 0, "juros": 0, "desconto": 0, "taxa": 0},
        }
        if metodo:
            item["metodo_pagamento"] = metodo
        itens.append(item)
    payload = {
        "data_competencia": data_competencia.isoformat(),
        "valor": _money(valor),
        "descricao": descricao,
        "observacao": observacao,
        "id_cliente": id_cliente,
        "conta_financeira": conta_id,
        "rateio": [{"id_categoria": categoria_id, "valor": _money(valor)}],
        "condicao_pagamento": {"parcelas": itens},
    }

    if dry_run():
        logger.info("[DRY_RUN] POST /v1/financeiro/contas-a-receber %s", json.dumps(payload, ensure_ascii=False))
        return _fake_id(), [_fake_id() for _ in parcelas]

    resp = _request("POST", "/v1/financeiro/contas-a-receber", servico="criar_evento_financeiro", json_body=payload)
    try:
        dados = resp.json()
    except ValueError:
        dados = {}
    evento_id = dados.get("id")
    retornadas = (dados.get("condicao_pagamento") or {}).get("parcelas") or dados.get("parcelas") or []
    ids = [p.get("id") for p in retornadas if p.get("id")]
    if len(ids) < len(parcelas) and evento_id:
        lista = listar_parcelas_evento(evento_id)
        lista.sort(key=lambda p: str(p.get("data_vencimento") or ""))
        ids = [p.get("id") for p in lista if p.get("id")]
    if len(ids) != len(parcelas):
        _log_erro_ca("criar_evento_financeiro", resp.status_code,
                     f"Esperava {len(parcelas)} parcelas, veio {len(ids)}. Body: {resp.text[:1000]}", payload)
        raise RespostaIncompletaError(
            evento_id, f"Receita criada no CA (evento {evento_id}) mas com {len(ids)}/{len(parcelas)} ids de parcela. "
                       "Conferir no Conta Azul antes de reenviar.")
    logger.info("Receita criada no CA evento=%s parcelas=%d valor=%s", evento_id, len(ids), valor)
    return evento_id, ids


def listar_parcelas_evento(evento_id: str) -> list[dict]:
    """GET /v1/financeiro/eventos-financeiros/{id}/parcelas."""
    if not evento_id or dry_run():
        return []
    resp = _request("GET", f"/v1/financeiro/eventos-financeiros/{evento_id}/parcelas",
                    servico="listar_parcelas_evento")
    return _itens(resp.json())


# --- baixa ----------------------------------------------------------------------------------------
def buscar_baixa(id_parcela: str) -> str | None:
    """Id de uma baixa já existente para a parcela (idempotência) ou None."""
    if dry_run():
        return None
    try:
        resp = _request("GET", "/v1/financeiro/baixas", servico="buscar_baixa", params={"id_parcela": id_parcela})
    except ContaAzulApiError as exc:
        if exc.status_code == 404:
            return None
        raise
    existentes = _itens(resp.json())
    return next((b.get("id") for b in existentes if b.get("id")), None)


def realizar_baixa(*, id_parcela: str, data_pagamento: date, valor: Decimal, metodo: str | None,
                   conta_id: str, observacao: str) -> str:
    """POST /v1/financeiro/baixas para 1 parcela. Retorna o id da baixa."""
    if not conta_id:
        raise ValueError("Configure a conta financeira padrão (conta_azul_config) antes de realizar baixas.")
    payload = {
        "id_parcela": id_parcela,
        "data_pagamento": data_pagamento.isoformat(),
        "composicao_valor": {"valor_bruto": _money(valor), "multa": 0, "juros": 0, "desconto": 0, "taxa": 0},
        "conta_financeira": conta_id,
        "observacao": observacao,
    }
    if metodo:
        payload["metodo_pagamento"] = metodo

    if dry_run():
        logger.info("[DRY_RUN] POST /v1/financeiro/baixas %s", json.dumps(payload, ensure_ascii=False))
        return _fake_id()

    resp = _request("POST", "/v1/financeiro/baixas", servico="realizar_baixa", json_body=payload)
    try:
        baixa_id = resp.json().get("id")
    except (ValueError, AttributeError):
        baixa_id = None
    if not baixa_id:
        logger.warning("Baixa sem id na resposta (parcela=%s): %s", id_parcela, resp.text[:300])
        baixa_id = id_parcela
    return baixa_id


# --- mensagens ------------------------------------------------------------------------------------
_MENSAGENS = [
    ("403", "A conta do Conta Azul não está ativa. Contate o suporte do Conta Azul."),
    ("END_TRIAL", "O período de testes do Conta Azul expirou."),
    ("401", "A conexão com o Conta Azul expirou. Clique em 'Conectar' novamente."),
    ("não conectado", "Conta Azul não conectado. Clique em 'Conectar'."),
    ("id_cliente", "Cliente não encontrado no Conta Azul."),
    ("rateio", "Categoria inválida no Conta Azul."),
    ("conta_financeira", "Conta financeira inválida ou não configurada."),
    ("composicao_valor", "Composição de valores inválida."),
    ("parcela", "Parcela não encontrada ou já baixada no Conta Azul."),
    ("ConnectError", "Não foi possível conectar ao Conta Azul."),
]


def traduzir_erro_para_usuario(exc: Exception) -> str:
    """Mensagem para a UI. Sem correspondência → texto real truncado (o operador precisa ver o erro)."""
    msg = f"{type(exc).__name__}: {exc}"
    for chave, amigavel in _MENSAGENS:
        if chave.lower() in msg.lower():
            return amigavel
    return f"Falha na integração: {str(exc)[:400]}"
