"""Identidade única (RN-07, ver services/conta_azul/__init__.py): registros da Eskolare e do Sophia que são a mesma pessoa.

O sistema só sugere; a união é sempre decisão do usuário (tela Identidades). O sync do
Conta Azul só envia pedidos de clientes com identidade confirmada.
"""
import logging
from collections import defaultdict
from typing import Literal

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.database import SessionLocal
from app.services.conta_azul import contatos
from app.services.conta_azul.settings import tabela
from app.services.pessoas import comparar, cpf_valido, normalizar_nome, so_digitos

logger = logging.getLogger(__name__)

Chave = tuple[str, str]                       # (origem, chave)
Situacao = Literal["cpf_diferente", "analisar", "cpf_igual", "sem_semelhantes", "confirmada"]
OrigemTela = Literal["customers", "orders", "payments"]


class IdentidadeNaoEncontradaError(Exception):
    """Cliente, pedido, pagamento ou identidade inexistente."""


class ConflitoIdentidadeError(Exception):
    """Registro ou CPF já usado em outra identidade."""


# --- leitura dos registros -------------------------------------------------------------------
_SQL_REGISTROS = """
    SELECT 'eskolare' AS origem, c.eskolare_uid::text AS chave, c.full_name AS nome, c.tax_document AS cpf,
           lower(trim(c.email)) AS email, NULL AS aluno, FALSE AS pedido
    FROM public.eskolare_customers c
    UNION ALL
    SELECT DISTINCT 'eskolare', c.eskolare_uid::text, o.customer_name, o.customer_cpf, lower(trim(c.email)), NULL,
           o.status IN ('invoiced', 'delivered')
    FROM public.eskolare_orders o JOIN public.eskolare_customers c ON lower(trim(c.email)) = lower(trim(o.customer_email))
    UNION ALL
    SELECT 'sophia', COALESCE(r.sophia_id::text, 'r' || r.id), r.nome, r.cpf, lower(trim(r.email)), t.nome, FALSE
    FROM public.student_responsible r LEFT JOIN public.student t ON t.id = r.student_id
"""


def carregar_registros(s) -> dict[Chave, dict]:
    """Todos os registros das duas bases, cada um com os nomes, CPFs e e-mails que já usou."""
    regs: dict[Chave, dict] = {}
    for origem, chave, nome, cpf, email, aluno, pedido in s.execute(text(_SQL_REGISTROS)).all():
        r = regs.setdefault((origem, chave), {
            "origem": origem, "chave": chave, "nomes": [], "chaves_nome": [], "cpfs": [], "emails": [],
            "alunos": [], "tem_pedido": False})
        nome, cpf = " ".join((nome or "").split()), so_digitos(cpf)
        if nome and (k := normalizar_nome(nome)) not in r["chaves_nome"]:
            r["nomes"].append(nome)
            r["chaves_nome"].append(k)
        for valor, lista in ((cpf if cpf_valido(cpf) else None, "cpfs"), (email, "emails"), (aluno, "alunos")):
            if valor and valor not in r[lista]:
                r[lista].append(valor)
        r["tem_pedido"] = r["tem_pedido"] or bool(pedido)
    return regs


def _carregar_identidades(s) -> dict[str, dict]:
    rows = s.execute(text(f"""
        SELECT i.id::text AS id, i.nome, i.cpf, i.emails, i.confirmado_por, i.atualizado_em,
               COALESCE(c.modo, 'auto') AS modo, c.contato_uuid, c.contato_nome, c.completado_em IS NOT NULL AS completado,
               ARRAY(SELECT m.origem || ':' || m.chave FROM public.identidade_membro m WHERE m.identidade_id = i.id) AS membros
        FROM public.identidade i LEFT JOIN {tabela('identidade_contato_ca')} c ON c.identidade_id = i.id
    """)).mappings().all()
    return {r["id"]: {**r, "emails": list(r["emails"]), "membros": [tuple(m.split(":", 1)) for m in r["membros"]]}
            for r in rows}


def _nome_padrao(s) -> str:
    return s.execute(text("SELECT nome_padrao FROM public.identidade_config")).scalar() or "sophia"


def salvar_nome_padrao(valor: Literal["sophia", "eskolare"]) -> None:
    with SessionLocal() as s:
        s.execute(text("INSERT INTO public.identidade_config (id, nome_padrao) VALUES (TRUE, :v) "
                       "ON CONFLICT (id) DO UPDATE SET nome_padrao = EXCLUDED.nome_padrao"), {"v": valor})
        s.commit()


# --- propostas (puro) ---------------------------------------------------------------------------
def _sugestoes(base: list[Chave], regs: dict[Chave, dict]) -> dict[Chave, tuple[list[str], bool]]:
    """Registros parecidos com algum da base: {chave: (motivos, cpf_diferente)}."""
    cpfs_base = {c for k in base for c in regs[k]["cpfs"]}
    achados = {}
    for k, r in regs.items():
        if k in base:
            continue
        motivos = list(dict.fromkeys(m for b in base for m in comparar(regs[b], r)[0]))
        if motivos:
            achados[k] = (motivos, bool(cpfs_base and r["cpfs"] and not cpfs_base & set(r["cpfs"])))
    return achados


def escolher_nome(chaves: list[Chave], regs: dict[Chave, dict], padrao: str) -> str | None:
    """RN-07: nome na forma padrão; sem registro nessa origem, o da outra. O mais completo ganha."""
    for origem in dict.fromkeys((padrao, "sophia", "eskolare")):
        nomes = [n for k in chaves if k[0] == origem for n in regs[k]["nomes"]]
        if nomes:
            return max(nomes, key=len)
    return None


def montar_proposta(base: Chave, regs: dict, identidades: dict, padrao: str) -> dict:
    """RN-07: o que a tela mostra para uma pessoa, registros já marcados + sugestões para o usuário decidir.

    Pré-marcados: os da identidade confirmada ou, se pendente, os de CPF idêntico.
    """
    dono = {m: i for i in identidades.values() for m in i["membros"] if m in regs}
    atual = dono.get(base)
    marcados = [base] if atual is None else [m for m in atual["membros"] if m in regs]
    if atual is None:
        cpfs = set(regs[base]["cpfs"])
        marcados += [k for k, r in regs.items() if k != base and cpfs & set(r["cpfs"])]
    # Registro de outra identidade confirmada só entra com todos os seus companheiros
    for k in list(marcados):
        if (outra := dono.get(k)) and outra is not atual:
            marcados += [m for m in outra["membros"] if m in regs and m not in marcados]

    sugestoes = _sugestoes(marcados, regs)
    for k in list(sugestoes):
        for m in (dono.get(k) or {"membros": []})["membros"]:
            if m in regs and m not in marcados:
                sugestoes.setdefault(m, (["mesma_identidade"], False))

    cpfs_marcados = list(dict.fromkeys(c for k in marcados for c in regs[k]["cpfs"]))
    if atual:
        situacao = "confirmada"
    elif len(cpfs_marcados) > 1 or any(d for _, d in sugestoes.values()):
        situacao = "cpf_diferente"
    elif sugestoes:
        situacao = "analisar"
    else:
        situacao = "cpf_igual" if len(marcados) > 1 else "sem_semelhantes"

    def linha(k: Chave, marcado: bool, motivos: list[str], cpf_dif: bool) -> dict:
        r, i = regs[k], dono.get(k)
        return {**{c: r[c] for c in ("origem", "chave", "nomes", "cpfs", "emails", "alunos", "tem_pedido")},
                "marcado": marcado, "motivos": motivos, "cpf_diferente": cpf_dif,
                "identidade": {"id": i["id"], "nome": i["nome"]} if i and i is not atual else None}

    registros = [linha(k, True, comparar(regs[base], regs[k])[0] if k != base else [], False) for k in marcados]
    registros += [linha(k, False, m, d) for k, (m, d) in sorted(sugestoes.items(), key=lambda x: (x[1][1], -len(x[1][0])))]
    vizinha = atual or next((dono[k] for k in marcados if k in dono), None)
    return {
        "base": base[1], "situacao": situacao, "registros": registros,
        "contato": {"modo": vizinha["modo"], "id": vizinha["contato_uuid"], "nome": vizinha["contato_nome"]}
                   if vizinha else {"modo": "auto", "id": None, "nome": None},
        "nome": atual["nome"] if atual else escolher_nome(marcados, regs, padrao),
        "cpf": atual["cpf"] if atual else (cpfs_marcados[0] if len(cpfs_marcados) == 1 else None),
        "tem_pedido": any(regs[k]["tem_pedido"] for k in marcados),
        "identidade": None if not atual else {
            "id": atual["id"], "confirmado_por": atual["confirmado_por"], "atualizado_em": atual["atualizado_em"]},
    }


# --- consultas da tela ----------------------------------------------------------------------------
def listar(limit: int, offset: int, situacao: str | None = None, search: str | None = None,
           so_com_pedidos: bool = True) -> dict:
    """1 linha por pessoa. `situacao` = uma das Situacao ou 'pendente'. `resumo` ignora situação e busca."""
    with SessionLocal() as s:
        regs, identidades, padrao = carregar_registros(s), _carregar_identidades(s), _nome_padrao(s)
    vistos: set[Chave] = set()
    pessoas = []
    for k in regs:
        if k[0] != "eskolare" or k in vistos:
            continue
        p = montar_proposta(k, regs, identidades, padrao)
        vistos |= {(r["origem"], r["chave"]) for r in p["registros"] if r["marcado"]}
        if p["tem_pedido"] or not so_com_pedidos:
            pessoas.append(p)

    contagem: dict[str, int] = defaultdict(int)
    for p in pessoas:
        contagem[p["situacao"]] += 1
    if situacao:
        pessoas = [p for p in pessoas if p["situacao"] == situacao or (situacao == "pendente" and p["situacao"] != "confirmada")]
    if (termo := normalizar_nome(search)):
        digitos = so_digitos(search)
        pessoas = [p for p in pessoas if any(
            any(termo in normalizar_nome(v) for v in r["nomes"] + r["emails"] + r["alunos"])
            or (len(digitos) >= 3 and any(digitos in c for c in r["cpfs"])) for r in p["registros"] if r["marcado"])]
    pessoas.sort(key=lambda p: normalizar_nome(p["nome"]) or "~")
    return {"total": len(pessoas), "items": pessoas[offset:offset + limit], "nome_padrao": padrao,
            "resumo": {"por_situacao": dict(contagem), "total": sum(contagem.values())}}


_SQL_BASE: dict[OrigemTela, str] = {
    "customers": "SELECT eskolare_uid::text FROM public.eskolare_customers WHERE eskolare_uid = CAST(:u AS uuid)",
    "orders": """SELECT c.eskolare_uid::text FROM public.eskolare_orders o
        JOIN public.eskolare_customers c ON lower(trim(c.email)) = lower(trim(o.customer_email))
        WHERE o.eskolare_uid = CAST(:u AS uuid)""",
    "payments": """SELECT c.eskolare_uid::text FROM public.eskolare_payments p
        JOIN public.eskolare_orders o ON o.eskolare_uid = p.order_uid
        JOIN public.eskolare_customers c ON lower(trim(c.email)) = lower(trim(o.customer_email))
        WHERE p.eskolare_uid = CAST(:u AS uuid)""",
}


def abrir(origem: OrigemTela, uid: str) -> dict:
    """Proposta da pessoa a partir de um cliente, pedido ou pagamento."""
    with SessionLocal() as s:
        base = s.execute(text(_SQL_BASE[origem]), {"u": uid}).scalar()
        if not base:
            raise IdentidadeNaoEncontradaError("Cliente não encontrado. Sincronize a Eskolare e tente de novo.")
        regs = carregar_registros(s)
        return {**montar_proposta(("eskolare", base), regs, _carregar_identidades(s), _nome_padrao(s)),
                "nome_padrao": _nome_padrao(s)}


def _reunir(membros: list[Chave], regs: dict[Chave, dict]) -> dict:
    """Nomes, CPFs e e-mails de todos os membros, sem repetição."""
    faltam = [m for m in membros if m not in regs]
    if faltam:
        raise IdentidadeNaoEncontradaError("Registro não encontrado. Atualize a página.")
    return {c: list(dict.fromkeys(v for m in membros for v in regs[m][c])) for c in ("nomes", "chaves_nome", "cpfs", "emails")}


def candidatos_ca(membros: list[Chave]) -> list[dict]:
    """Contatos do Conta Azul parecidos com a união dos registros (consulta ao vivo)."""
    with SessionLocal() as s:
        pessoa = _reunir(membros, carregar_registros(s))
    return contatos.candidatos(pessoa)


# --- decisão do usuário ------------------------------------------------------------------------------
def _validar(item: dict, regs: dict, identidades: dict) -> tuple[dict, list[str]]:
    """RN-07, garantida no servidor: (dados da pessoa, ids das identidades que ela substitui). Mensagens vão para a tela."""
    membros = list(dict.fromkeys(item["membros"]))
    if not any(o == "eskolare" for o, _ in membros):
        raise ValueError("Escolha ao menos um registro da Eskolare.")
    pessoa = _reunir(membros, regs)
    nome, cpf = item["nome"], item["cpf"]
    if nome not in pessoa["nomes"]:
        raise ValueError("Escolha um dos nomes dos registros selecionados.")
    if pessoa["cpfs"] and cpf not in pessoa["cpfs"]:
        raise ValueError(f"{nome}: os registros têm CPFs diferentes. Escolha qual usar." if len(pessoa["cpfs"]) > 1
                         else f"{nome}: o CPF não pertence aos registros selecionados.")
    if len(pessoa["cpfs"]) > 1 and not item["cpf_confirmado"]:      # RN-07: CPFs diferentes exigem escolha
        raise ValueError(f"{nome}: os registros têm CPFs diferentes. Confirme qual usar.")
    if not pessoa["cpfs"] and cpf:
        raise ValueError(f"{nome}: o CPF não pertence aos registros selecionados.")

    substituidas = []
    for i in identidades.values():
        ativos = {m for m in i["membros"] if m in regs}
        # A identidade em edição pode perder membros; as outras só podem entrar inteiras
        if ativos & set(membros) and i["id"] != item["id"]:
            if not ativos <= set(membros):
                raise ConflitoIdentidadeError(f"{nome}: há registro que já pertence à identidade de {i['nome']}. "
                                              "Inclua todos os registros dela ou desfaça-a antes.")
            substituidas.append(i["id"])
    if item["id"] and item["id"] not in identidades:
        raise IdentidadeNaoEncontradaError("Esta identidade foi desfeita. Atualize a página.")
    return {"nome": nome, "cpf": cpf, "emails": pessoa["emails"], "membros": membros}, substituidas


def salvar(itens: list[dict], usuario: str | None) -> list[str]:
    """Confirma 1+ identidades numa transação: ou todas, ou nenhuma. Retorna os ids.

    item: id|None, membros, nome, cpf, cpf_confirmado, contato {modo, id, nome}.
    Os e-mails são sempre a união de todos os registros.
    """
    ids = []
    try:
        with SessionLocal() as s:
            regs, identidades = carregar_registros(s), _carregar_identidades(s)
            for item in itens:
                p, substituidas = _validar(item, regs, identidades)
                alvo = item["id"] or (substituidas.pop(0) if substituidas else None)
                if substituidas:
                    s.execute(text("DELETE FROM public.identidade WHERE id = ANY(CAST(:ids AS uuid[]))"), {"ids": substituidas})
                dados = {"nome": p["nome"], "cpf": p["cpf"], "emails": p["emails"], "por": usuario}
                if alvo:
                    s.execute(text("UPDATE public.identidade SET nome = :nome, cpf = :cpf, emails = :emails, "
                                   "confirmado_por = :por, atualizado_em = NOW() WHERE id = CAST(:id AS uuid)"), {**dados, "id": alvo})
                    s.execute(text("DELETE FROM public.identidade_membro WHERE identidade_id = CAST(:id AS uuid)"), {"id": alvo})
                else:
                    alvo = s.execute(text("INSERT INTO public.identidade (nome, cpf, emails, confirmado_por) "
                                          "VALUES (:nome, :cpf, :emails, :por) RETURNING id::text"), dados).scalar_one()
                s.execute(text("INSERT INTO public.identidade_membro (origem, chave, identidade_id) VALUES (:o, :c, CAST(:id AS uuid))"),
                          [{"o": o, "c": c, "id": alvo} for o, c in p["membros"]])
                c = item["contato"]
                # completado_em volta a NULL: e-mails/CPF novos precisam ir para o contato
                s.execute(text(f"""
                    INSERT INTO {tabela('identidade_contato_ca')} (identidade_id, modo, contato_uuid, contato_nome)
                    VALUES (CAST(:id AS uuid), :modo, :uuid, :nome)
                    ON CONFLICT (identidade_id) DO UPDATE SET modo = EXCLUDED.modo, contato_uuid = EXCLUDED.contato_uuid,
                        contato_nome = EXCLUDED.contato_nome, completado_em = NULL, atualizado_em = NOW()
                """), {"id": alvo, "modo": c["modo"], "uuid": c["id"] if c["modo"] == "usar" else None,
                       "nome": c["nome"] if c["modo"] == "usar" else None})
                for velha in substituidas:
                    identidades.pop(velha, None)
                identidades[alvo] = {"id": alvo, "nome": p["nome"], "membros": p["membros"]}
                ids.append(alvo)
            s.commit()
    except IntegrityError as e:
        if "uq_identidade_cpf" in str(e.orig):
            raise ConflitoIdentidadeError("Já existe outra identidade com este CPF. O Conta Azul não aceita dois contatos "
                                          "com o mesmo CPF: una as duas.") from e
        raise ConflitoIdentidadeError("Um dos registros já pertence a outra identidade. Atualize a página.") from e
    logger.info("[identidade] %d confirmada(s)", len(ids))
    return ids


def desfazer(identidade_id: str) -> None:
    """Volta os registros a pendentes. Receitas e contato já criados no CA continuam lá."""
    with SessionLocal() as s:
        n = s.execute(text("DELETE FROM public.identidade WHERE id = CAST(:id AS uuid)"), {"id": identidade_id}).rowcount
        s.commit()
    if not n:
        raise IdentidadeNaoEncontradaError("Identidade não encontrada.")
    logger.info("[identidade] %s desfeita", identidade_id)


# --- para o sync -------------------------------------------------------------------------------------
def carregar_para_envio() -> dict[str, dict]:
    """RN-07: {e-mail do pedido: pessoa} só das identidades confirmadas (formato de contatos.resolver)."""
    with SessionLocal() as s:
        identidades = _carregar_identidades(s)
        regs = carregar_registros(s) if identidades else {}
    por_email = {}
    for i in identidades.values():
        membros = [m for m in i["membros"] if m in regs]
        pessoa = {**i, "chaves_nome": list(dict.fromkeys(
            [normalizar_nome(i["nome"]), *(k for m in membros for k in regs[m]["chaves_nome"])]))}
        for m in membros:
            if m[0] == "eskolare":
                por_email |= {e: pessoa for e in regs[m]["emails"]}
    return por_email
