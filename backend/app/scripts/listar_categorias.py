from app.services.conta_azul.auth import _get_valid_access_token
from app.services.conta_azul.settings import ContaAzulSettings
import httpx

def listar():
    token = _get_valid_access_token()
    settings = ContaAzulSettings()
    
    with httpx.Client() as client:
        resp = client.get(
            f"{settings.api_base_url}/v1/categorias",
            headers={"Authorization": f"Bearer {token}"},
            params={"tipo": "RECEITA", "tamanho_pagina": 50}
        )
        resp.raise_for_status()
        
        categorias = resp.json().get("itens", [])
        print("\n--- CATEGORIAS DO CONTA AZUL ---")
        for cat in categorias:
            print(f"UUID: {cat['id']} | Nome: {cat['nome']}")
        print("--------------------------------\n")

if __name__ == "__main__":
    listar()