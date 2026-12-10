"""Contato (cliente) no Conta Azul a partir de uma identidade confirmada (RN-07 e RN-08).

Comportamento real da API, verificado na conta de teste em 2026-12-10:
- POST com CPF já cadastrado → 400. NUNCA recriar sem CPF: geraria o contato duplicado.
- PATCH aceita CPF repetido → conferir antes de preencher.
- O filtro `emails` compara o campo inteiro: não acha contato com 2+ e-mails. Por isso
  a busca por nome é sempre feita junto.
- `busca` procura as palavras do nome em qualquer ordem, sem acento.
"""
import logging
import uuid

from sqlalchemy import text

from app.database import SessionLocal
from app.services.pessoas import comparar, normalizar_nome, so_digitos
from .receitas import ResultadoIncertoError, _formatar_documento, _itens, _request, dry_run
from .settings import tabela

logger = logging.getLogger(__name__)

POR_PAGINA = 50


class RevisarIdentidadeError(Exception):
    """RN-08: há contato parecido no CA, só o usuário decide se é a mesma pessoa."""


def separar_emails(campo: str | None) -> list[str]:
    """Campo `email` do CA ("a@x, b@y") → lista normalizada, sem repetição."""
    return list(dict.fromkeys(e.strip().lower() for e in (campo or "").replace(";", ",").split(",") if e.strip()))


def _contato(p: dict) -> dict:
    nome = p.get("nome") or ""
    doc = so_digitos(p.get("documento") or p.get("cpf") or p.get("cnpj"))
    return {"id": p["id"], "nome": nome or "(sem nome)", "cpfs": [doc] if doc else [], "emails": separar_emails(p.get("email")),
            "ativo": p.get("ativo", True), "chaves_nome": [k] if (k := normalizar_nome(nome)) else []}


def _buscar(**filtro) -> list[dict]:
    resp = _request("GET", "/v1/pessoas", servico="buscar_contato", params={**filtro, "tamanho_pagina": POR_PAGINA})
    return [_contato(p) for p in _itens(resp.json()) if p.get("id")]


def _publico(c: dict, **extra) -> dict:
    return {"id": c["id"], "nome": c["nome"], "cpf": c["cpfs"][0] if c["cpfs"] else None,
            "emails": c["emails"], "ativo": c["ativo"], **extra}


def pesquisar(termo: str) -> list[dict]:
    """Busca livre da tela (nome ou documento)."""
    return [_publico(c) for c in _buscar(busca=termo.strip(), tipo_perfil="Cliente")]


def candidatos(pessoa: dict) -> list[dict]:
    """Contatos do CA parecidos com a pessoa, com `motivos` e `cpf_diferente`. CPF igual primeiro."""
    achados: dict[str, dict] = {}
    for cpf in pessoa["cpfs"]:
        achados |= {c["id"]: c for c in _buscar(documentos=cpf)}
    for email in pessoa["emails"]:
        achados |= {c["id"]: c for c in _buscar(emails=email)}
    # Primeiro + último nome: acha variações ("Ana P. Lima" × "Ana Paula Lima")
    termos = dict.fromkeys(" ".join(dict.fromkeys((p[0], p[-1]))) for n in pessoa["chaves_nome"] if (p := n.split()))
    for termo in termos:
        achados |= {c["id"]: c for c in _buscar(busca=termo)}
    saida = []
    for c in achados.values():
        motivos, cpf_diferente = comparar(pessoa, c)
        if motivos:
            saida.append(_publico(c, motivos=motivos, cpf_diferente=cpf_diferente))
    return sorted(saida, key=lambda c: ("cpf_igual" not in c["motivos"], c["cpf_diferente"], c["nome"]))


def _salvar(identidade_id: str, **campos) -> None:
    """Campos são nomes fixos do código, nunca entrada do usuário."""
    sets = ", ".join(f"{k} = :{k}" for k in campos)
    with SessionLocal() as s:
        s.execute(text(f"""
            INSERT INTO {tabela('identidade_contato_ca')} (identidade_id, {', '.join(campos)})
            VALUES (CAST(:id AS uuid), {', '.join(':' + k for k in campos)})
            ON CONFLICT (identidade_id) DO UPDATE SET {sets}, atualizado_em = NOW()
        """), {"id": identidade_id, **campos})
        s.commit()


def _completar(contato_id: str, pessoa: dict) -> None:
    """RN-08: acrescenta ao contato só o que falta: e-mails novos e CPF vazio. Nunca apaga nem troca."""
    atual = _request("GET", f"/v1/pessoas/{contato_id}", servico="obter_contato").json()
    existentes = separar_emails(atual.get("email"))
    novos = [e for e in pessoa["emails"] if e not in existentes]
    patch: dict = {"email": ", ".join(existentes + novos)} if novos else {}
    if pessoa["cpf"] and not so_digitos(atual.get("documento")):
        if any(c["id"] != contato_id for c in _buscar(documentos=pessoa["cpf"])):
            raise RevisarIdentidadeError("Outro contato do Conta Azul já tem este CPF. Revise a identidade.")
        patch |= _formatar_documento(pessoa["cpf"])
    if patch:
        _request("PATCH", f"/v1/pessoas/{contato_id}", servico="completar_contato", json_body=patch)
        logger.info("[contato] %s completado: %s", contato_id, sorted(patch))


def _criar(pessoa: dict) -> str:
    payload = {"nome": pessoa["nome"], "tipo_pessoa": "Física", "perfis": [{"tipo_perfil": "Cliente"}],
               **_formatar_documento(pessoa["cpf"])}
    if pessoa["emails"]:
        payload["email"] = ", ".join(pessoa["emails"])
    contato_id = _request("POST", "/v1/pessoas", servico="criar_contato", json_body=payload).json().get("id")
    if not contato_id:
        raise ResultadoIncertoError("Conta Azul não devolveu o id do contato criado.")
    return contato_id


def resolver(pessoa: dict) -> str:
    """RN-08: id do contato no CA para uma identidade confirmada.

    `pessoa` (identidade.carregar_para_envio): id, nome, cpf, emails, chaves_nome, modo, contato_uuid, contato_nome, completado.
    - contato já definido → completa uma vez e usa;
    - CPF idêntico e único no CA → usa;
    - outro contato parecido → RevisarIdentidadeError (só em modo 'auto': em 'criar' o usuário já viu a lista);
    - nada parecido → cria com nome, CPF e todos os e-mails.
    """
    if dry_run():
        return pessoa["contato_uuid"] or f"DRYRUN-CONTATO-{uuid.uuid5(uuid.NAMESPACE_OID, pessoa['id'])}"

    contato_id, nome = pessoa["contato_uuid"], pessoa["contato_nome"]
    if contato_id and pessoa["completado"]:
        return contato_id

    criado = False
    if not contato_id:
        alvo = {"cpfs": [pessoa["cpf"]] if pessoa["cpf"] else [], "emails": pessoa["emails"],
                "chaves_nome": pessoa["chaves_nome"]}
        lista = candidatos(alvo)
        iguais = [c for c in lista if "cpf_igual" in c["motivos"]]
        if len(iguais) == 1 and iguais[0]["ativo"]:
            contato_id, nome = iguais[0]["id"], iguais[0]["nome"]
        elif iguais or (lista and pessoa["modo"] != "criar"):
            raise RevisarIdentidadeError(
                f"Há {len(lista)} contato(s) parecido(s) com {pessoa['nome']} no Conta Azul. Revise a identidade.")
        else:
            try:
                contato_id, nome, criado = _criar(pessoa), pessoa["nome"], True
            except ResultadoIncertoError:
                # RN-10: pode ter sido criado; na próxima vez procurar de novo, não criar às cegas
                _salvar(pessoa["id"], modo="auto")
                raise
        _salvar(pessoa["id"], contato_uuid=contato_id, contato_nome=nome)
        logger.info("[contato] identidade=%s contato=%s criado=%s", pessoa["id"], contato_id, criado)
    if not criado:
        _completar(contato_id, pessoa)
    with SessionLocal() as s:
        s.execute(text(f"UPDATE {tabela('identidade_contato_ca')} SET completado_em = NOW() "
                       "WHERE identidade_id = CAST(:id AS uuid)"), {"id": pessoa["id"]})
        s.commit()
    return contato_id


def empresa_conectada() -> dict:
    """RN-11: dados da empresa dona do token, a tela mostra antes de enviar."""
    d = _request("GET", "/v1/pessoas/conta-conectada", servico="conta_conectada").json()
    return {"nome": d.get("nome_fantasia") or d.get("razao_social") or "(sem nome)", "documento": d.get("documento") or None}
