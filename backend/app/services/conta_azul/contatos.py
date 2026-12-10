# backend/app/services/conta_azul/contatos.py
import logging
import httpx
from sqlalchemy import text
from app.database import SessionLocal
from app.services.conta_azul.auth import _get_valid_access_token
from app.services.conta_azul.settings import ContaAzulSettings

logger = logging.getLogger(__name__)

def obter_ou_criar_contato(nome: str, cpf: str = None) -> str:
    """Retorna o UUID do contato (cliente) no Conta Azul."""
    nome_limpo = nome.strip().upper()
    
    # 1. Consulta banco local
    with SessionLocal() as session:
        row = session.execute(
            text("SELECT contato_uuid FROM conta_azul_contato WHERE nome = :nome"),
            {"nome": nome_limpo}
        ).first()
        if row:
            return row.contato_uuid

    # 2. Busca na API
    token = _get_valid_access_token()
    settings = ContaAzulSettings()
    headers = {"Authorization": f"Bearer {token}"}
    base_url = settings.api_base_url

    with httpx.Client(timeout=30.0) as client:
        # Busca pessoa
        resp = client.get(
            f"{base_url}/v1/pessoas",
            headers=headers,
            params={"busca": nome_limpo, "tipo_perfil": "Cliente", "tamanho_pagina": 10}
        )
        resp.raise_for_status()
        
        itens = resp.json().get("items", [])
        
        # Validação rigorosa: o nome deve ser EXATAMENTE igual
        uuid_encontrado = None
        for item in itens:
            if item.get("nome", "").strip().upper() == nome_limpo:
                uuid_encontrado = item["id"]
                break

        if not uuid_encontrado:
            # 3. Cria se não existir
            payload = {"nome": nome_limpo, "tipo_pessoa": "Física", "perfis": [{"tipo_perfil": "Cliente"}]}
            
            # Lógica de CPF/CNPJ (simplificada para exemplo)
            if cpf:
                numeros = "".join(filter(str.isdigit, str(cpf)))
                if len(numeros) == 11:
                    payload["cpf"] = f"{numeros[:3]}.{numeros[3:6]}.{numeros[6:9]}-{numeros[9:]}"
            
            resp_post = client.post(f"{base_url}/v1/pessoas", headers=headers, json=payload)
            if not resp_post.ok:
                # Se der erro 400 pelo CPF, tenta de novo sem CPF
                if resp_post.status_code == 400 and "cpf" in payload:
                    payload.pop("cpf")
                    resp_post = client.post(f"{base_url}/v1/pessoas", headers=headers, json=payload)
                
                resp_post.raise_for_status()
            
            uuid_encontrado = resp_post.json()["id"]

    # 4. Salva no banco local
    with SessionLocal() as session:
        session.execute(
            text("INSERT INTO conta_azul_contato (nome, contato_uuid) VALUES (:nome, :uuid) ON CONFLICT (nome) DO NOTHING"),
            {"nome": nome_limpo, "uuid": uuid_encontrado}
        )
        session.commit()
        
    return uuid_encontrado