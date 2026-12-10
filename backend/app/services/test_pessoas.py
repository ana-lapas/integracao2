"""Testes da comparação de pessoas."""
import pytest

from app.services import pessoas as P


@pytest.mark.parametrize("cpf,ok", [("11144477735", True), ("52998224725", True), ("11144477734", False),
                                    ("00000000000", False), ("123", False), (None, False)])
def test_cpf_valido(cpf, ok):
    assert P.cpf_valido(cpf) is ok


@pytest.mark.parametrize("a,b,ok", [
    ("ANA PAULA LIMA", "ANA LIMA", True),                # nome do meio omitido
    ("ANA PAULA LIMA", "ANA PAULA LYMA", True),          # digitação
    ("ANA LIMA", "PAULA LIMA", False),                   # familiar
    ("ANA", "ANA LIMA", False),                          # só o primeiro nome não basta
    ("ANA LIMA", "ANA SOUZA", False),
    ("", "", False),
])
def test_nomes_parecidos(a, b, ok):
    assert P.nomes_parecidos(a, b) is ok and P.nomes_parecidos(b, a) is ok


@pytest.mark.parametrize("a,b,ok", [
    ("ana.lima@gmail.com", "ana.lima@hotmail.com", True), ("ana.lima1@x.com", "ana.lima@x.com", True),
    ("ana@a.com", "ana@b.com", False), ("bruno.s@x.com", "ana.lima@x.com", False),
])
def test_emails_parecidos(a, b, ok):
    assert P.emails_parecidos(a, b) is ok


def test_comparar_sinaliza_cpf_diferente():
    a = {"chaves_nome": ["ANA LIMA"], "cpfs": ["1"], "emails": ["ana.lima@x.com"]}
    assert P.comparar(a, {**a, "cpfs": ["2"]}) == (["nome_igual", "email_igual"], True)
    assert P.comparar(a, {**a, "cpfs": []}) == (["nome_igual", "email_igual"], False)      # ausente não é conflito
    assert P.comparar(a, a)[0] == ["cpf_igual", "nome_igual", "email_igual"]
