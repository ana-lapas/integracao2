"""Router das identidades: o usuário decide quais registros são a mesma pessoa."""
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, model_validator

from app.api.v1.erros_ca import erros_ca
from app.core.security import require_auth
from app.services import identidade

router = APIRouter(prefix="/api/v1/identidades", tags=["identidades"], dependencies=[Depends(require_auth)])


class Membro(BaseModel):
    origem: Literal["eskolare", "sophia"]
    chave: str = Field(min_length=1, max_length=64)


class ContatoCA(BaseModel):
    modo: Literal["auto", "usar", "criar"] = "auto"
    id: str | None = Field(None, max_length=255)
    nome: str | None = Field(None, max_length=255)

    @model_validator(mode="after")
    def _usar_exige_id(self):
        if self.modo == "usar" and not self.id:
            raise ValueError("Escolha o contato do Conta Azul.")
        return self


class IdentidadeIn(BaseModel):
    id: UUID | None = None
    membros: list[Membro] = Field(min_length=1, max_length=50)
    nome: str = Field(min_length=1, max_length=255)
    cpf: str | None = Field(None, pattern=r"^\d{11}$")
    cpf_confirmado: bool = False          # obrigatório quando os registros têm CPFs diferentes
    contato: ContatoCA = ContatoCA()


class LoteIn(BaseModel):
    itens: list[IdentidadeIn] = Field(min_length=1, max_length=300)


class MembrosIn(BaseModel):
    membros: list[Membro] = Field(min_length=1, max_length=50)


class NomePadraoIn(BaseModel):
    nome_padrao: Literal["sophia", "eskolare"]


def _pares(membros: list[Membro]) -> list[tuple[str, str]]:
    return [(m.origem, m.chave) for m in membros]


@contextmanager
def _erros() -> Iterator[None]:
    try:
        yield
    except identidade.IdentidadeNaoEncontradaError as e:
        raise HTTPException(404, str(e)) from e
    except identidade.ConflitoIdentidadeError as e:
        raise HTTPException(409, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e


@router.get("")
def listar(
    limit: int = Query(50, ge=1, le=300),
    offset: int = Query(0, ge=0),
    situacao: identidade.Situacao | Literal["pendente"] | None = None,
    search: str | None = Query(None, max_length=100),
    so_com_pedidos: bool = True,
):
    """1 linha por pessoa, com os registros parecidos. Nada é unido sem confirmação."""
    return identidade.listar(limit, offset, situacao, search, so_com_pedidos)


@router.get("/{origem}/{uid}")
def abrir(origem: identidade.OrigemTela, uid: UUID):
    """Pessoa de um cliente, pedido ou pagamento."""
    with _erros():
        return identidade.abrir(origem, str(uid))


@router.post("/contatos-ca")
def contatos_ca(body: MembrosIn):
    """Contatos do Conta Azul parecidos com os registros escolhidos (consulta ao vivo)."""
    with _erros(), erros_ca():
        return identidade.candidatos_ca(_pares(body.membros))


@router.post("")
def salvar(body: LoteIn, user: dict = Depends(require_auth)):
    """Confirma 1 ou várias identidades: todas ou nenhuma."""
    itens = [{**i.model_dump(), "id": str(i.id) if i.id else None, "membros": _pares(i.membros)} for i in body.itens]
    with _erros():
        return {"ids": identidade.salvar(itens, user.get("email"))}


@router.put("/nome-padrao")
def nome_padrao(body: NomePadraoIn):
    """Forma padrão do nome sugerido: Sophia ou Eskolare."""
    identidade.salvar_nome_padrao(body.nome_padrao)
    return body


@router.delete("/{identidade_id}")
def desfazer(identidade_id: UUID):
    """Volta os registros a pendentes. Não mexe no Conta Azul."""
    with _erros():
        identidade.desfazer(str(identidade_id))
    return {"ok": True}
