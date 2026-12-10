"""Testes das identidades (sem banco real, sem CA real)."""
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.v1 import identidades as api
from app.core.security import require_auth
from app.services import identidade as I
from app.services.pessoas import normalizar_nome

C1, C2 = "11144477735", "52998224725"
UID = "11111111-1111-1111-1111-111111111111"


def _r(origem, chave, nome, cpf=None, email=None, pedido=True):
    return (origem, chave), {"origem": origem, "chave": chave, "nomes": [nome] if nome else [],
                             "chaves_nome": [normalizar_nome(nome)] if nome else [], "cpfs": [cpf] if cpf else [],
                             "emails": [email] if email else [], "alunos": [], "tem_pedido": pedido and origem == "eskolare"}


E1, S1 = ("eskolare", "e1"), ("sophia", "s1")
REGS = dict([
    _r("eskolare", "e1", "Ana Lima", C1, "ana.lima@x.com"),
    _r("sophia", "s1", "ANA PAULA LIMA", C1, "ana.paula@y.com"),
])


def _ident(id_, membros, nome="X", **kw):
    return {"id": id_, "nome": nome, "cpf": None, "emails": [], "confirmado_por": "a", "atualizado_em": None, "modo": "auto",
            "contato_uuid": None, "contato_nome": None, "completado": False, "membros": membros, **kw}


def _proposta(regs, identidades=None, base=E1, padrao="sophia"):
    return I.montar_proposta(base, regs, identidades or {}, padrao)


def _marcados(p):
    return {(r["origem"], r["chave"]) for r in p["registros"] if r["marcado"]}


def test_cpf_igual_vem_marcado_mas_continua_pendente():
    p = _proposta(REGS)
    assert p["situacao"] == "cpf_igual" and p["identidade"] is None and _marcados(p) == {E1, S1}
    assert p["nome"] == "ANA PAULA LIMA" and p["cpf"] == C1
    assert _proposta(REGS, padrao="eskolare")["nome"] == "Ana Lima"


def test_nome_parecido_e_so_sugestao():
    regs = REGS | dict([_r("sophia", "s1", "Ana Paula Lima")])
    p = _proposta(regs)
    assert p["situacao"] == "analisar" and _marcados(p) == {E1}
    assert p["registros"][1]["motivos"] == ["nome_parecido"] and not p["registros"][1]["cpf_diferente"]


def test_cpf_diferente_fica_destacado_e_desmarcado():
    regs = REGS | dict([_r("sophia", "s1", "Ana Lima", C2, "ana.lima@x.com")])
    p = _proposta(regs)
    assert p["situacao"] == "cpf_diferente" and _marcados(p) == {E1} and p["registros"][1]["cpf_diferente"]


def test_sem_semelhantes():
    assert _proposta({E1: REGS[E1]})["situacao"] == "sem_semelhantes"


def test_novo_cliente_parecido_com_identidade_traz_todos_os_registros_dela():
    regs = REGS | dict([_r("eskolare", "e2", "Ana Lima", C1, "novo@x.com")])
    ident = {"i": _ident("i", [E1, S1], "Ana", modo="usar", contato_uuid="c9", contato_nome="ANA CA")}
    p = _proposta(regs, ident, base=("eskolare", "e2"))
    assert _marcados(p) == {("eskolare", "e2"), E1, S1}
    assert p["contato"] == {"modo": "usar", "id": "c9", "nome": "ANA CA"}


# --- salvar ---------------------------------------------------------------------------------------
def _item(**kw):
    return {"id": None, "membros": [E1, S1], "nome": "Ana Lima", "cpf": C1, "cpf_confirmado": False,
            "contato": {"modo": "auto", "id": None, "nome": None}, **kw}


def _validar(regs=REGS, identidades=None, **kw):
    return I._validar(_item(**kw), regs, identidades or {})


def test_emails_de_todos_os_registros_sao_guardados():
    pessoa, _ = _validar()
    assert pessoa["emails"] == ["ana.lima@x.com", "ana.paula@y.com"]


def test_cpfs_diferentes_exigem_escolha_explicita():
    regs = REGS | dict([_r("sophia", "s1", "Ana Lima", C2)])
    for kw in ({"cpf": None}, {"cpf": C1}, {"cpf": "39053344705", "cpf_confirmado": True}):
        with pytest.raises(ValueError, match="CPF"):
            _validar(regs, **kw)
    assert _validar(regs, cpf=C2, cpf_confirmado=True)[0]["cpf"] == C2


@pytest.mark.parametrize("kw", [{"nome": "Outra"}, {"cpf": C2}, {"membros": [S1], "nome": "ANA PAULA LIMA"}])
def test_recusa_dados_que_nao_sao_dos_registros(kw):
    with pytest.raises(ValueError):
        _validar(**kw)


def test_registro_de_outra_identidade_so_entra_com_ela_inteira():
    regs = REGS | dict([_r("sophia", "s2", "Ana L", None)])
    outra = {"i": _ident("i", [S1, ("sophia", "s2")], "Ana")}
    with pytest.raises(I.ConflitoIdentidadeError):
        _validar(regs, outra)
    assert _validar(regs, outra, membros=[E1, S1, ("sophia", "s2")])[1] == ["i"]
    assert _validar(regs, {"i": _ident("i", [E1, S1])}, id="i", membros=[E1])[1] == []    # editar pode remover


def test_lote_e_tudo_ou_nada():
    with patch.object(I, "SessionLocal") as sl, patch.object(I, "carregar_registros", return_value=REGS), \
         patch.object(I, "_carregar_identidades", return_value={}), patch.object(I, "tabela", side_effect=str):
        s = sl.return_value.__enter__.return_value
        with pytest.raises(ValueError):
            I.salvar([_item(), _item(membros=[E1], nome="Errado")], "u")
        s.commit.assert_not_called()


def test_envio_mapeia_todos_os_emails_da_pessoa():
    regs = REGS | dict([_r("eskolare", "e2", "Ana P Lima", C1, "dois@x.com")])
    ident = {"i": _ident("i", [E1, ("eskolare", "e2"), S1], "Ana Lima")}
    with patch.object(I, "SessionLocal"), patch.object(I, "carregar_registros", return_value=regs), \
         patch.object(I, "_carregar_identidades", return_value=ident):
        mapa = I.carregar_para_envio()
    assert set(mapa) == {"ana.lima@x.com", "dois@x.com"} and mapa["dois@x.com"] is mapa["ana.lima@x.com"]
    assert mapa["dois@x.com"]["chaves_nome"] == ["ANA LIMA", "ANA P LIMA", "ANA PAULA LIMA"]


def test_registros_descartam_cpf_invalido():
    s = MagicMock()
    s.execute.return_value.all.return_value = [
        ("eskolare", "e", None, "000.000.000-00", "a@x", None, False), ("eskolare", "e", " Ana  Lima ", "111.444.777-35", "a@x", None, True),
        ("sophia", "1", "Ana", None, None, "Aluno 1", False), ("sophia", "1", "ANA", None, None, "Aluno 2", False)]
    r = I.carregar_registros(s)
    assert r[("eskolare", "e")] | {} == {"origem": "eskolare", "chave": "e", "nomes": ["Ana Lima"], "chaves_nome": ["ANA LIMA"],
                                         "cpfs": [C1], "emails": ["a@x"], "alunos": [], "tem_pedido": True}
    assert r[("sophia", "1")]["alunos"] == ["Aluno 1", "Aluno 2"] and r[("sophia", "1")]["nomes"] == ["Ana"]


# --- rotas -------------------------------------------------------------------------------------------
@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[require_auth] = lambda: {"email": "u@x.com"}
    return TestClient(app)


BASE = "/api/v1/identidades"
CORPO = {"itens": [{"membros": [{"origem": "eskolare", "chave": "e1"}], "nome": "Ana", "cpf": C1}]}


def test_rotas_exigem_jwt(client):
    client.app.dependency_overrides.clear()
    for m, r in (("GET", ""), ("POST", ""), ("GET", f"/orders/{UID}"), ("POST", "/contatos-ca"), ("PUT", "/nome-padrao"), ("DELETE", f"/{UID}")):
        assert client.request(m, BASE + r).status_code == 401


def test_salvar_registra_quem_confirmou(client):
    with patch.object(api.identidade, "salvar", return_value=["i"]) as salvar:
        assert client.post(BASE, json=CORPO).json() == {"ids": ["i"]}
    (itens, usuario), _ = salvar.call_args
    assert usuario == "u@x.com" and itens[0]["membros"] == [("eskolare", "e1")] and itens[0]["contato"]["modo"] == "auto"


@pytest.mark.parametrize("erro,status", [(ValueError("x"), 422), (I.ConflitoIdentidadeError("x"), 409), (I.IdentidadeNaoEncontradaError("x"), 404)])
def test_erros_viram_http(client, erro, status):
    with patch.object(api.identidade, "salvar", side_effect=erro):
        assert client.post(BASE, json=CORPO).status_code == status


def test_usar_contato_exige_id(client):
    corpo = {"itens": [{**CORPO["itens"][0], "contato": {"modo": "usar"}}]}
    assert client.post(BASE, json=corpo).status_code == 422
