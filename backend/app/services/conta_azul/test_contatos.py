"""Testes do contato no CA, com as respostas reais observadas na conta de teste."""
from unittest.mock import MagicMock, patch

import pytest

from app.services.conta_azul import contatos as C
from app.services.conta_azul.receitas import ContaAzulApiError, ResultadoIncertoError

CPF, OUTRO = "11144477735", "52998224725"


def _pessoa(**kw):
    return {"id": "i1", "nome": "Ana Lima", "cpf": CPF, "emails": ["a@x.com", "b@y.com"], "chaves_nome": ["ANA LIMA"], "modo": "auto",
            "contato_uuid": None, "contato_nome": None, "completado": False, **kw}


def _ca(id_="c1", nome="ANA LIMA", documento=CPF, email="a@x.com", ativo=True):
    return {"id": id_, "nome": nome, "documento": documento, "email": email, "ativo": ativo}


@pytest.fixture
def ca():
    """CA em memória: `pessoas` são devolvidas conforme o filtro; registra as chamadas."""
    pessoas, chamadas = [], []

    def request(method, path, *, servico, json_body=None, params=None):
        chamadas.append((method, path, json_body))
        r = MagicMock()
        if method == "POST":
            r.json.return_value = {"id": "novo"}
        elif path == "/v1/pessoas":
            p = params
            r.json.return_value = {"items": [x for x in pessoas if (
                x["documento"] == p["documentos"] if "documentos" in p else x["email"] == p["emails"] if "emails" in p
                else all(t in x["nome"].upper() for t in p["busca"].split()))] or None}
        else:
            r.json.return_value = next((x for x in pessoas if path.endswith(x["id"])), {})
        return r

    with patch.object(C, "_request", side_effect=request) as req, patch.object(C, "dry_run", return_value=False), \
         patch.object(C, "SessionLocal"), patch.object(C, "tabela", side_effect=str), patch.object(C, "_salvar") as salvar:
        yield {"pessoas": pessoas, "chamadas": chamadas, "req": req, "salvar": salvar}


def _feitas(ca, metodo):
    return [c[2] for c in ca["chamadas"] if c[0] == metodo]


def test_cria_com_cpf_e_todos_os_emails(ca):
    assert C.resolver(_pessoa()) == "novo"
    assert _feitas(ca, "POST") == [{"nome": "Ana Lima", "tipo_pessoa": "Física", "perfis": [{"tipo_perfil": "Cliente"}],
                                    "cpf": "111.444.777-35", "email": "a@x.com, b@y.com"}]
    ca["salvar"].assert_called_once_with("i1", contato_uuid="novo", contato_nome="Ana Lima")


def test_cpf_identico_reaproveita_e_soma_emails(ca):
    ca["pessoas"].append(_ca(nome="ANA P LIMA", email="velho@z.com"))
    assert C.resolver(_pessoa()) == "c1"
    assert _feitas(ca, "POST") == []
    assert _feitas(ca, "PATCH") == [{"email": "velho@z.com, a@x.com, b@y.com"}]      # nada é apagado


@pytest.mark.parametrize("parecido", [
    _ca(documento=""),                                   # mesmo nome, sem CPF
    _ca(documento=OUTRO),                                # mesmo nome, outro CPF
    _ca(nome="Maria", documento="", email="b@y.com"),    # só o e-mail
    _ca(ativo=False),                                    # CPF igual, mas inativo
])
def test_qualquer_duvida_para_e_pede_revisao(ca, parecido):
    ca["pessoas"].append(parecido)
    with pytest.raises(C.RevisarIdentidadeError):
        C.resolver(_pessoa())
    assert _feitas(ca, "POST") == [] and _feitas(ca, "PATCH") == []


def test_criar_novo_por_decisao_do_usuario(ca):
    ca["pessoas"].append(_ca(documento=OUTRO))
    assert C.resolver(_pessoa(modo="criar")) == "novo"


def test_contato_escolhido_recebe_so_o_que_falta(ca):
    ca["pessoas"].append(_ca(documento="", email="a@x.com"))
    assert C.resolver(_pessoa(modo="usar", contato_uuid="c1")) == "c1"
    assert _feitas(ca, "PATCH") == [{"email": "a@x.com, b@y.com", "cpf": "111.444.777-35"}]


def test_nao_repete_cpf_que_ja_esta_em_outro_contato(ca):
    """O PATCH do CA aceita CPF repetido: a checagem é nossa."""
    ca["pessoas"] += [_ca(documento=""), _ca("c2", "OUTRA")]
    with pytest.raises(C.RevisarIdentidadeError):
        C.resolver(_pessoa(modo="usar", contato_uuid="c1"))
    assert _feitas(ca, "PATCH") == []


def test_contato_completo_nao_chama_o_ca(ca):
    assert C.resolver(_pessoa(contato_uuid="c1", completado=True)) == "c1"
    assert ca["chamadas"] == []


def test_cpf_recusado_nao_recria_sem_documento(ca):
    with patch.object(C, "_criar", side_effect=ContaAzulApiError(400, "Já existe uma pessoa cadastrada com o CPF", "x")) as criar:
        with pytest.raises(ContaAzulApiError):
            C.resolver(_pessoa())
    criar.assert_called_once()
    ca["salvar"].assert_not_called()


def test_criacao_incerta_volta_a_procurar(ca):
    with patch.object(C, "_criar", side_effect=ResultadoIncertoError("x")), pytest.raises(ResultadoIncertoError):
        C.resolver(_pessoa(modo="criar"))
    ca["salvar"].assert_called_once_with("i1", modo="auto")


def test_dry_run_nao_chama_o_ca(ca):
    with patch.object(C, "dry_run", return_value=True):
        assert C.resolver(_pessoa()) == C.resolver(_pessoa()) != C.resolver(_pessoa(id="i2"))
    assert ca["chamadas"] == []


def test_candidatos_mostram_cpf_diferente_por_ultimo(ca):
    ca["pessoas"] += [_ca("dif", documento=OUTRO), _ca("igual", "ANA P LIMA")]
    r = C.candidatos({"cpfs": [CPF], "emails": [], "chaves_nome": ["ANA LIMA"]})
    assert [(c["id"], c["cpf_diferente"]) for c in r] == [("igual", False), ("dif", True)]
    assert C.separar_emails("A@x.com, b@y.com;a@x.com") == ["a@x.com", "b@y.com"]
