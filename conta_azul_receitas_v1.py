# services/conta_azul_receitas.py
import logging
from pdb import pm
from pydoc import text
from sqlalchemy import text
from .conta_azul import _get_valid_access_token
from datetime import datetime
import sys
import os
import pandas as pd
import time
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
import requests
from app.database import engine, SessionLocal
from typing import Optional, Tuple

# Configuração do logger local para rastreamento de operações financeiras
logger = logging.getLogger(__name__)

def obter_configuracao():
    """
    Busca a configuração padrão salva no banco de dados local.
    """
    with engine.connect() as conn:
        result = conn.execute(
            text("SELECT conta_financeira, categoria FROM conta_azul_config LIMIT 1")
        ).first()
        
        if result:
            return {
                "conta_financeira_id": result.conta_financeira,
                "categoria_id": result.categoria
            }
        return None

def definir_configuracao(conta_financeira_id: str, categoria_id: str):
    """
    Salva ou atualiza a conta bancária e categoria de receita padrão na tabela do banco de dados.
    """
    with engine.begin() as conn:
        # Limpa registros antigos para manter apenas a configuração vigente
        conn.execute(text("DELETE FROM conta_azul_config;"))
        
        # Insere a nova configuração ativa usando os nomes de colunas existentes no banco
        conn.execute(
            text("""
                INSERT INTO conta_azul_config (conta_financeira, categoria)
                VALUES (:conta_id, :cat_id);
            """),
            {"conta_id": conta_financeira_id, "cat_id": categoria_id}
        )

def _log_erro_ca(servico: str, status_code: int, resposta_erro: str, payload_enviado=None):
    """Grava erro do Conta Azul em `conta_azul_log` com sessão própria e commit.
    
    Centraliza o padrão que hoje está duplicado em criar_evento_financeiro e 
    atualizar_parcela_conta_azul. Toda chamada à API deve usar este helper 
    em qualquer caminho de falha.
    """
    db_session = SessionLocal()
    try:
        registrar_log_erro(
            session=db_session,
            servico=servico,
            status_code=status_code,
            resposta_erro=resposta_erro,
            payload_enviado=payload_enviado,
        )
    except Exception as log_err:
        logger.error(f"Falha ao gravar log de erro no banco: {log_err}")
    finally:
        db_session.close()
        
import unicodedata
def _normalizar_chave(texto: str) -> str:
    """Remove acentos, converte para maiúsculo e padroniza espaços (Auxiliar local)."""
    if not texto:
        return ""
    nfkd_form = unicodedata.normalize('NFKD', texto)
    texto_sem_acento = "".join([c for c in nfkd_form if not unicodedata.combining(c)])
    return " ".join(texto_sem_acento.strip().upper().split())

import re

def _extrair_item_base(descricao_lancamento: str) -> str:
    """Extrai o nome base do item de forma limpa, removendo responsável, boleto e qualquer padrão de parcela (ex: 8/12, 1/1)."""
    if not descricao_lancamento:
        return ""
    
    # 1. Se vier no formato composto, pega a parte do item (após o '|')
    texto_analise = descricao_lancamento.split("|")[-1] if "|" in descricao_lancamento else descricao_lancamento

    # 2. Remove de forma agressiva qualquer final de string que contenha traço e barra de parcelas (ex: "- 8/12", "- 9/20", "- 1/1")
    # Isso lida com espaços extras antes ou depois dos hífens
    texto_limpo = re.sub(r'\s*[-–—]\s*\d+/\d+\s*$', '', texto_analise).strip()
    
    # Caso ainda venha algum formato alternativo de parcela no final, remove também
    texto_limpo = re.sub(r'\s+\d+/\d+\s*$', '', texto_limpo).strip()

    # 3. Normaliza (remove acentos, converte 'º'/'ª' para 'O'/'A', maiúsculo e limpa espaços)
    texto_aux = texto_limpo.replace('º', 'O').replace('º', 'O').replace('ª', 'A')
    return _normalizar_chave(texto_aux)

def obter_categoria_mapeada(descricao_lancamento: str) -> Optional[str]:
    """Retorna o UUID do Conta Azul de forma inteligente, tratando variações de Ensino Médio, Uniformes e Séries."""
    chave_busca = _extrair_item_base(descricao_lancamento)
    if not chave_busca:
        return None
    
    # Normaliza eventuais graus minúsculos do Ensino Médio (ex: 1° ANO -> 1O ANO)
    chave_busca = chave_busca.replace("°", "O").replace("º", "O")
    
    logger.info(f"[CATEGORIA] Buscando mapeamento para chave normalizada: '{chave_busca}' (Original: '{descricao_lancamento}')")

    with SessionLocal() as session:
        # 1. Tenta a busca exata primeiro (considerando o nome exato da série/peça)
        row = session.execute(
            text("""
                SELECT uuid_conta_azul 
                FROM mapeamento_categorias 
                WHERE REPLACE(UPPER(nome_sophia), 'º', 'O') = REPLACE(UPPER(:desc), 'º', 'O')
                  AND uuid_conta_azul IS NOT NULL 
                  AND uuid_conta_azul <> 'PENDENTE_VINCULAR'
                LIMIT 1
            """),
            {"desc": chave_busca}
        ).first()
        
        if row:
            return row.uuid_conta_azul

        # 2. FALLBACK INTELIGENTE POR GRUPOS ESPECÍFICOS:
        
        # Ensino Fundamental (Se o cliente quer separado, tenta achar a série específica via ILIKE)
        if "ENSINO FUNDAMENTAL" in chave_busca:
            mestre = session.execute(text("SELECT uuid_conta_azul FROM mapeamento_categorias WHERE UPPER(nome_sophia) ILIKE :p LIMIT 1"), {"p": f"%{chave_busca}%"}).first()
            if mestre: return mestre.uuid_conta_azul
            # Se não achar a série exata, pega a categoria pai
            mestre = session.execute(text("SELECT uuid_conta_azul FROM mapeamento_categorias WHERE nome_sophia = 'ENSINO FUNDAMENTAL' LIMIT 1")).first()
            if mestre: return mestre.uuid_conta_azul

        # Ensino Médio
        if "ENSINO MEDIO" in chave_busca:
            mestre = session.execute(text("SELECT uuid_conta_azul FROM mapeamento_categorias WHERE UPPER(nome_sophia) ILIKE :p LIMIT 1"), {"p": f"%{chave_busca}%"}).first()
            if mestre: return mestre.uuid_conta_azul
            mestre = session.execute(text("SELECT uuid_conta_azul FROM mapeamento_categorias WHERE nome_sophia = 'ENSINO MEDIO' LIMIT 1")).first()
            if mestre: return mestre.uuid_conta_azul

        # Educação Infantil
        if "EDUCACAO INFANTIL" in chave_busca or "BERCARIO" in chave_busca or "INFANTIA" in chave_busca or "MATERNALIS" in chave_busca:
            mestre = session.execute(text("SELECT uuid_conta_azul FROM mapeamento_categorias WHERE UPPER(nome_sophia) ILIKE :p LIMIT 1"), {"p": f"%{chave_busca}%"}).first()
            if mestre: return mestre.uuid_conta_azul
            mestre = session.execute(text("SELECT uuid_conta_azul FROM mapeamento_categorias WHERE nome_sophia = 'EDUCACAO INFANTIL' LIMIT 1")).first()
            if mestre: return mestre.uuid_conta_azul

        # Livros Didáticos e Paradidáticos
        if "LIVROS" in chave_busca:
            mestre = session.execute(text("SELECT uuid_conta_azul FROM mapeamento_categorias WHERE UPPER(nome_sophia) ILIKE :p LIMIT 1"), {"p": f"%{chave_busca}%"}).first()
            if mestre: return mestre.uuid_conta_azul
            mestre = session.execute(text("SELECT uuid_conta_azul FROM mapeamento_categorias WHERE nome_sophia = 'LIVROS DIDATICOS' LIMIT 1")).first()
            if mestre: return mestre.uuid_conta_azul

        # Uniformes e Peças de Vestuário (Bermuda, Saia, Camiseta, Jardineira)
        # Se contiver termos de roupa, tenta achar a categoria mestre genérica da peça (ex: "BERMUDA", "SAIA", "CAMISETA")
        pecas_uniforme = ["BERMUDA", "SAIA", "CAMISETA", "JARDINEIRA", "CALCA", "CASACO", "CAMISA", "SHORT"]
        if any(peca in chave_busca for peca in pecas_uniforme):
            for peca in pecas_uniforme:
                if peca in chave_busca:
                    mestre = session.execute(text("SELECT uuid_conta_azul FROM mapeamento_categorias WHERE UPPER(nome_sophia) = :p LIMIT 1"), {"p": peca}).first()
                    if mestre: return mestre.uuid_conta_azul

        # Aulas Extras (Reforço, Violino, Teclado, Canto Coral, Artes, etc.)
        if "REFORCO" in chave_busca or "VIOLINO" in chave_busca or "TECLADO" in chave_busca or "ARTES" in chave_busca or "CANTO" in chave_busca or "COSTURA" in chave_busca:
            palavra_chave = chave_busca.split()[0]
            mestre = session.execute(text("SELECT uuid_conta_azul FROM mapeamento_categorias WHERE nome_sophia ILIKE :p LIMIT 1"), {"p": f"%{palavra_chave}%"}).first()
            if mestre: return mestre.uuid_conta_azul

    # 3. Fallback final seguro
    return obter_uuid_categoria_padrao()

def obter_uuid_categoria_padrao() -> Optional[str]:
    """Busca o UUID de uma categoria padrão de fallback (ex: 'Recebimentos') diretamente do banco local."""
    with SessionLocal() as session:
        # Tenta achar 'RECEBIMENTOS' ou pega a primeira categoria válida cadastrada
        row = session.execute(
            text("""
                SELECT uuid_conta_azul 
                FROM mapeamento_categorias 
                WHERE nome_sophia ILIKE '%RECEBIMENTO%'
                  AND uuid_conta_azul IS NOT NULL 
                  AND uuid_conta_azul <> 'PENDENTE_VINCULAR'
                LIMIT 1
            """)
        ).first()
        
        if row:
            return row.uuid_conta_azul
            
        row_any = session.execute(
            text("""
                SELECT uuid_conta_azul 
                FROM mapeamento_categorias 
                WHERE uuid_conta_azul IS NOT NULL 
                  AND uuid_conta_azul <> 'PENDENTE_VINCULAR'
                LIMIT 1
            """)
        ).first()
        
        if row_any:
            return row_any.uuid_conta_azul
            
    return None

def obter_nome_categoria_por_descricao(descricao: str) -> str:
    """Retorna o nome legível da categoria a partir da descrição do lançamento."""
    chave_busca = _extrair_item_base(descricao)
    if not chave_busca:
        return "Recebimentos"
        
    with engine.connect() as conn:
        row = conn.execute(
            text("""
                SELECT categoria_conta_azul 
                FROM mapeamento_categorias 
                WHERE nome_sophia = :desc
            """),
            {"desc": chave_busca}
        ).first()
        if row and row.categoria_conta_azul:
            return row.categoria_conta_azul
            
    return descricao.strip()

def sincronizar_mapeamento_categorias() -> int:
    """
    Busca todas as categorias de receita do Conta Azul e popula a tabela
    mapeamento_categorias, normalizando o nome (removendo acentos) para 
    garantir correspondência exata com as descrições do Sophia.
    """
    categorias = listar_categorias_receita()  
    if not categorias:
        logger.warning("Nenhuma categoria de receita retornada pela API do Conta Azul.")
        return 0

    with engine.begin() as conn:
        for cat in categorias:
            # Normaliza o nome removendo acentos e espaços extras para servir de chave infalível
            nome_normalizado = _normalizar_chave(cat["nome"])

            conn.execute(
                text("""
                    INSERT INTO mapeamento_categorias 
                        (nome_sophia, uuid_conta_azul, categoria_conta_azul)
                    VALUES (:nome, :uuid, :nome_original)
                    ON CONFLICT (nome_sophia) DO UPDATE SET
                        uuid_conta_azul = EXCLUDED.uuid_conta_azul,
                        categoria_conta_azul = EXCLUDED.categoria_conta_azul,
                        criado_em = NOW()
                """),
                {
                    "nome": nome_normalizado,
                    "uuid": cat["id"],
                    "nome_original": cat["nome"]
                }
            )
    
    logger.info(f"{len(categorias)} categorias sincronizadas no mapeamento.")
    return len(categorias)

def obter_ou_criar_contato(nome: str, cpf: str = None) -> str:
    """Retorna o UUID do contato (cliente) no Conta Azul, priorizando cache local."""
    nome_limpo = nome.strip().upper()
    
    # 1. Consulta banco local (Fonte de verdade para evitar chamadas de API desnecessárias)
    from app.services.cache_sync import SessionLocal
    session = SessionLocal()
    try:
        row = session.execute(
            text("SELECT contato_uuid FROM conta_azul_contato WHERE nome = :nome"),
            {"nome": nome_limpo}
        ).first()
        if row:
            return row.contato_uuid
    finally:
        session.close()

    # 2. Busca na API caso não tenha no banco local
    token = _get_valid_access_token()
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    resp = requests.get(
        "https://api-v2.contaazul.com/v1/pessoas",
        headers={"Authorization": f"Bearer {token}"},
        params={"busca": nome_limpo, "tipo_perfil": "Cliente", "tamanho_pagina": 10}
    )
    resp.raise_for_status()
    
    dados_busca = resp.json()
    itens = dados_busca.get("items", []) if isinstance(dados_busca, dict) else []

    if itens:
        uuid = itens[0]["id"]
    else:
        # 3. Cria se não existir
        payload = {"nome": nome_limpo, "tipo_pessoa": "Física", "perfis": [{"tipo_perfil": "Cliente"}]}
        doc_enviado = False

        if cpf and str(cpf).strip():
            # Extrai apenas os números
            numeros = "".join(filter(str.isdigit, str(cpf)))
            
            # O banco costuma preencher CPF com 14 posições colocando zeros à esquerda. Vamos limpar.
            if len(numeros) > 11 and numeros.startswith("000"):
                numeros = numeros[-11:] # Pega apenas os 11 dígitos reais
                
            if len(numeros) == 11 and numeros != "0" * 11:
                # Mascara de CPF exigida pelo Conta Azul
                payload["cpf"] = f"{numeros[:3]}.{numeros[3:6]}.{numeros[6:9]}-{numeros[9:]}"
                doc_enviado = True
            elif len(numeros) == 14 and numeros != "0" * 14:
                # Mascara de CNPJ exigida pelo Conta Azul
                payload["cnpj"] = f"{numeros[:2]}.{numeros[2:5]}.{numeros[5:8]}/{numeros[8:12]}-{numeros[12:]}"
                payload["tipo_pessoa"] = "Jurídica"
                doc_enviado = True

        resp_post = requests.post("https://api-v2.contaazul.com/v1/pessoas", headers=headers, json=payload)
        
        # O PLANO B (FALLBACK): Se a API der erro 400 (ex: CPF inválido na Receita) e a gente mandou o doc, 
        # engolimos o erro, removemos o documento do payload e tentamos cadastrar a pessoa SÓ com o NOME.
        if resp_post.status_code == 400 and doc_enviado:
            logger.warning(f"Conta Azul recusou o doc de {nome_limpo}. Tentando cadastrar sem documento. Erro: {resp_post.text}")
            payload.pop("cpf", None)
            payload.pop("cnpj", None)
            payload["tipo_pessoa"] = "Física"
            resp_post = requests.post("https://api-v2.contaazul.com/v1/pessoas", headers=headers, json=payload)

        # Lança erro mastigado caso a API ainda assim recuse o cadastro
        if not resp_post.ok:
            raise Exception(f"Falha ao criar cliente '{nome_limpo}' no Conta Azul. Detalhe da API: {resp_post.text}")
            
        uuid = resp_post.json()["id"]

    # 4. Salva no banco local para futuras consultas
    session = SessionLocal()
    try:
        session.execute(
            text("INSERT INTO conta_azul_contato (nome, contato_uuid) VALUES (:nome, :uuid) ON CONFLICT (nome) DO NOTHING"),
            {"nome": nome_limpo, "uuid": uuid}
        )
        session.commit()
    finally:
        session.close()
        
    # (fim da função, antes do `return uuid`)
    if not uuid or not str(uuid).strip():
        raise Exception(
            f"Conta Azul não retornou um ID válido para o contato '{nome_limpo}'."
        )
        
    return uuid

def listar_contas_financeiras():
    token = _get_valid_access_token()
    resp = requests.get(
        "https://api-v2.contaazul.com/v1/conta-financeira",
        headers={"Authorization": f"Bearer {token}"},
        params={"tamanho_pagina": 50, "apenas_ativo": True}
    )
    resp.raise_for_status()
    contas = resp.json().get("itens", [])
    return [{"id": c["id"], "nome": c["nome"]} for c in contas]

def traduzir_erro_para_usuario(exception: Exception) -> str:
    """Converte uma exceção técnica em uma mensagem clara.
    
    REGRA v2.1.2026.10.19: NUNCA esconder o erro real. O campo `mensagem`
    do payment_match vai guardar o texto técnico completo; esta função é
    usada apenas para exibição amigável na UI (st.error / st.warning).
    """
    msg_original = str(exception)

    mapeamento = [
        ("403", "A conta do Conta Azul não está mais ativa. Entre em contato com o suporte do Conta Azul para reativar o plano."),
        ("END_TRIAL", "O período de testes do Conta Azul expirou. Por favor, assine um plano para continuar usando a integração."),
        ("401", "A conexão com o Conta Azul expirou. Clique em 'Conectar com Conta Azul' novamente para reautorizar."),
        ("Token não encontrado", "Você ainda não conectou ao Conta Azul. Vá até a aba 'Conta Azul' e clique em 'Conectar'."),
        ("id_cliente", "O cliente não foi encontrado no Conta Azul. Verifique o nome/CPF do responsável."),
        ("id_fornecedor", "O fornecedor não foi encontrado no Conta Azul."),
        ("rateio", "Categoria de rateio inválida. Sincronize as categorias antes de reenviar."),
        ("conta_financeira", "Conta financeira inválida ou não configurada no Conta Azul."),
        ("composicao_valor", "Composição de valores inválida (líquido ≠ bruto + juros + multa - desconto)."),
        ("parcela", "Parcela não encontrada ou já baixada no Conta Azul."),
        ("date is not JSON serializable", "Erro interno: data inválida. Contate o suporte técnico."),
        ("Max retries exceeded", "Não foi possível conectar ao servidor. Verifique sua internet e tente novamente."),
        ("Failed to resolve", "Erro de rede. Verifique a conexão com a internet."),
    ]

    for chave, mensagem in mapeamento:
        if chave.lower() in msg_original.lower():
            return mensagem

    # ⚠️ NÃO retornar mensagem genérica. Retornar o texto real (truncado).
    # O operador precisa saber o que deu errado para conseguir resolver.
    return f"Falha na integração: {msg_original[:400]}"

def listar_categorias_receita() -> list:
    """Busca todas as categorias financeiras do tipo RECEITA na Conta Azul."""
    token = _get_valid_access_token()
    categorias = []
    
    # Lidando com a paginação (Fundamento de Escalabilidade)
    url = "https://api-v2.contaazul.com/v1/categorias"
    params = {"tipo": "RECEITA", "tamanho_pagina": 50, "pagina": 1}
    
    while True:
        resp = requests.get(url, headers={"Authorization": f"Bearer {token}"}, params=params)
        resp.raise_for_status()
        
        dados = resp.json()
        itens = dados.get("itens", [])
        if not itens:
            break # Sai do loop quando não houver mais itens
            
        categorias.extend([{"id": c["id"], "nome": c["nome"]} for c in itens])
        params["pagina"] += 1 # Vai para a próxima página
        
    return categorias

def registrar_log_erro(session, servico, status_code, resposta_erro, payload_enviado=None, **kwargs):
    # Aceita 'payload' caso venha de alguma chamada legada por keyword
    payload_final = payload_enviado if payload_enviado is not None else kwargs.get("payload")
    
    session.execute(
        text("""
            INSERT INTO conta_azul_log (servico, status_code, payload_enviado, resposta_erro)
            VALUES (:servico, :status_code, :payload, :erro)
        """),
        {
            "servico": servico,
            "status_code": status_code,
            "payload": str(payload_final),
            "erro": str(resposta_erro)
        }
    )
    session.commit()

def listar_parcelas_evento(evento_id: str) -> list:
    """Retorna parcelas de um evento financeiro no Conta Azul.

    Endpoint: GET /v1/financeiro/eventos-financeiros/{id}/parcelas
    (o antigo /v1/protocolo/{id} foi removido em 19/10/2026 — este é o substituto válido).
    """
    if not evento_id:
        return []
    token = _get_valid_access_token()
    url = f"https://api-v2.contaazul.com/v1/financeiro/eventos-financeiros/{evento_id}/parcelas"
    resp = requests.get(url, headers={"Authorization": f"Bearer {token}"})
    if not resp.ok:
        raise Exception(
            f"Erro ao listar parcelas do evento {evento_id}: "
            f"{resp.status_code} {resp.text[:300]}"
        )
    dados = resp.json()
    return dados if isinstance(dados, list) else dados.get("itens", [])

def criar_evento_financeiro(
    data_vencimento: str,
    valor: float,
    descricao: str,
    nome_cliente: str,
    conta_id: str = None,
    categoria_id: str = None,
    modo_async: bool = False,
    referencia_externa: str = None,
    multa: float = 0.0,
    juros: float = 0.0,
    desconto: float=0.0
) -> str:
    """
    Cria um evento financeiro (conta a receber) no Conta Azul e retorna o ID da parcela gerada.
    NÃO realiza a baixa.

    Args:
        data_vencimento: data de vencimento (YYYY-MM-DD)
        valor: valor do lançamento
        descricao: descrição do lançamento (ex.: "Mensalidade Janeiro/2026")
        nome_cliente: nome do responsável financeiro
        conta_id: ID da conta financeira no Conta Azul (opcional, usa a configurada)
        categoria_id: ID da categoria no Conta Azul (opcional, busca no mapeamento ou cria fallback)

    Returns:
        str: ID (UUID) da parcela criada no Conta Azul.
    """
    # ------------------------------------------------------------------
    # 1. Resolve conta financeira e categoria
    # ------------------------------------------------------------------
    t0 = time.time()
    config = obter_configuracao() or {}
    id_conta_final = conta_id or config.get("conta_financeira_id")

    if not id_conta_final:
        raise Exception(
            "Configure a conta financeira padrão antes de enviar receitas."
        )
    
    # 1. Resolve o UUID da categoria com base no mapeamento local
    if categoria_id:
        categoria_uuid = categoria_id
        logger.info(f"[CATEGORIA] Usando ID informado por parâmetro: {categoria_uuid}")
    else:
        categoria_uuid = obter_categoria_mapeada(descricao)
        if categoria_uuid:
            logger.info(f"[CATEGORIA] Mapeamento encontrado para '{descricao}' -> UUID: {categoria_uuid}")
        else:
            # Fallback seguro buscando direto do banco local (sem chamadas HTTP redundantes)
            categoria_uuid = obter_uuid_categoria_padrao()
            if not categoria_uuid:
                raise Exception(
                    "Nenhuma categoria válida encontrada no mapeamento local. "
                    "Execute a sincronização de categorias do Conta Azul primeiro."
                )
            logger.warning(f"[CATEGORIA] Mapeamento NÃO encontrado para '{descricao}'. Usando fallback local -> UUID: {categoria_uuid}")
            
    t1 = time.time()
    logger.info(f"[TIMER] Resolver categoria levou {t1 - t0:.2f}s")
    # ------------------------------------------------------------------
    # 2. Obtém / cria o contato (cliente) no Conta Azul
    # ------------------------------------------------------------------
    t2 = time.time()
    contato_uuid = obter_ou_criar_contato(nome_cliente)
    t3 = time.time()
    logger.info(f"[TIMER] obter_ou_criar_contato levou {t3 - t2:.2f}s")
    # ------------------------------------------------------------------
    # 3. Obtém token de acesso atualizado
    # ------------------------------------------------------------------
    t4 = time.time()
    token = _get_valid_access_token()
    t5 = time.time()
    logger.info(f"[TIMER] _get_valid_access_token levou {t5 - t4:.2f}s")
    # ------------------------------------------------------------------
    # 4. Monta e envia o payload do evento financeiro
    # ------------------------------------------------------------------
    descricao_final = f"{descricao} [Ref: {referencia_externa}]" if referencia_externa else descricao
    valor_liquido = valor + multa + juros - desconto
        
    logger.info(
        f"[PAYLOAD PREVISÃO] Criando evento Conta Azul (Ref: {referencia_externa}) | "
        f"Composição: Bruto=R${valor:.2f} (+) Multa=R${multa:.2f} (+) Juros=R${juros:.2f} "
        f"(-) Desc=R${desconto:.2f} => Líquido=R${valor_liquido:.2f}"
    )
    # ------------------------------------------------------------------
    # Tratamento blindado de data para o formato YYYY-MM-DD exigido pelo Conta Azul
    # ------------------------------------------------------------------
    from datetime import datetime

    data_vencimento_fmt = ""
    if data_vencimento:
        s_data = str(data_vencimento).strip()
        try:
            # Se vier no formato brasileiro 'DD/MM/YYYY' ou 'DD/MM/YYYY HH:MM:SS'
            if '/' in s_data:
                dt_obj = datetime.strptime(s_data[:10], '%d/%m/%Y')
                data_vencimento_fmt = dt_obj.strftime('%Y-%m-%d')
            else:
                # Se já vier no formato ISO ou similar, pega os 10 primeiros caracteres
                dt_obj = datetime.strptime(s_data[:10], '%Y-%m-%d')
                data_vencimento_fmt = dt_obj.strftime('%Y-%m-%d')
        except Exception:
            # Fallback de segurança caso venha em outro formato inesperado
            data_vencimento_fmt = s_data[:10]
            
    if not data_vencimento_fmt:
        raise Exception("Data de vencimento inválida ou vazia para o evento financeiro.")
    
    # Guard: sem UUID de cliente, a API sempre devolve 400. Falha cedo com
    # mensagem acionável, em vez de mandar "id_cliente": None e receber erro opaco.
    if not contato_uuid or not str(contato_uuid).strip():
        raise Exception(
            f"Não foi possível obter o ID do cliente '{nome_cliente}' no Conta Azul. "
            f"Verifique/cadastre o contato antes de reenviar."
        )
        
    payload_evento = {
        "data_competencia": data_vencimento_fmt,
        "valor": valor,
        "observacao": f"Recebimento de {nome_cliente}",
        "descricao": descricao_final,
        "id_cliente": contato_uuid,
        "conta_financeira": id_conta_final,
        "rateio": [{"id_categoria": categoria_uuid, "valor": valor}],
        "condicao_pagamento": {
            "parcelas": [
                {
                    "descricao": descricao,
                    "data_vencimento": data_vencimento_fmt,
                    "nota": f"Recebimento de {nome_cliente}",
                    "conta_financeira": id_conta_final,
                    "detalhe_valor": {
                        "valor_bruto": valor,
                        "multa": multa,
                        "juros": juros,
                        "desconto": desconto,
                        "taxa": 0,
                    },
                }
            ]
        },
    }

    logger.info(
        f"Criando evento financeiro para {nome_cliente} - R$ {valor:.2f}"
    )
    t6 = time.time()
    resp = requests.post(
        "https://api-v2.contaazul.com/v1/financeiro/contas-a-receber",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        json=payload_evento,
    )
    t7 = time.time()
    logger.info(f"[TIMER] POST contas-a-receber levou {t7 - t6:.2f}s")

    # Tratamento de erros HTTP
    if not resp.ok:
        erro_detalhado = resp.text
        logger.error(
            f"Erro {resp.status_code} no POST contas-a-receber. Resposta da API: {erro_detalhado}"
        )
        
        # Correção: Abre uma sessão real do banco para salvar o log de erro com segurança
        db_session = SessionLocal()
        try:
            registrar_log_erro(
                session=db_session,
                servico="criar_evento_financeiro",
                status_code=resp.status_code,
                resposta_erro=erro_detalhado,
                payload_enviado=payload_evento
            )
        except Exception as log_err:
            logger.error(f"Não foi possível gravar log de erro no banco: {log_err}")
        finally:
            db_session.close()

        raise Exception(
            f"Erro no Conta Azul ({resp.status_code}): {erro_detalhado}"
        )

        # =========================================================
    # PARSE DA RESPOSTA SÍNCRONA (POST 201)
    #
    # A API v2.1.2026.10.19 retorna 201 com a conta criada.
    # O ID da parcela pode estar em três caminhos diferentes
    # dependendo da versão/endpoint:
    #   1) dados["id"]                        → parcela direta (endpoint /v1/financeiro/contas-a-receber)
    #   2) dados["condicao_pagamento"]["parcelas"][0]["id"]  → evento com parcelas
    #   3) dados["parcelas"][0]["id"]         → variante
    #
    # Tentamos as três para robustez. Se nenhuma existir, logamos
    # o body COMPLETO para diagnóstico e falhamos explícito.
    # =========================================================
    try:
        dados = resp.json()
    except Exception as e_json:
        _log_erro_ca(
            servico="criar_evento_financeiro",
            status_code=resp.status_code,
            resposta_erro=f"Resposta 201 sem JSON válido. Content-Type={resp.headers.get('Content-Type')} Body={resp.text[:1000]}",
            payload_enviado=payload_evento,
        )
        raise Exception(
            f"Conta Azul retornou {resp.status_code} mas o corpo não é JSON válido "
            f"(Content-Type={resp.headers.get('Content-Type')}): {resp.text[:300]}"
        )

    # Extrai a PARCELA (não o evento). O evento ID fica disponível
    # em dados["id"] se algum dia precisarmos armazená-lo.
    parcelas = ((dados.get("condicao_pagamento") or {}).get("parcelas") or [])
    parcela_id = (parcelas[0].get("id") if parcelas else None) \
                 or ((dados.get("parcelas") or [{}])[0].get("id"))

    evento_id = dados.get("id")

    if not parcela_id:
        _log_erro_ca(
            servico="criar_evento_financeiro",
            status_code=resp.status_code,
            resposta_erro=f"Resposta 201 sem parcela[].id. Body: {resp.text[:1000]}",
            payload_enviado=payload_evento,
        )
        raise Exception(
            f"Conta Azul retornou {resp.status_code} sem o 'id' da parcela em "
            f"condicao_pagamento.parcelas[0]. Body: {resp.text[:400]}"
        )

    logger.info(
        f"Conta a receber criada. Evento={evento_id} | Parcela={parcela_id}"
    )
    return parcela_id, evento_id

def realizar_baixa(
    parcela_id: str,
    data_pagamento: str,
    valor: float,
    conta_id: str = None,
    metodo: str = "PIX_PAGAMENTO_INSTANTANEO",
    multa: float = 0.0,
    juros: float = 0.0,
    desconto: float = 0.0
) -> dict:
    """
    Realiza a baixa de uma parcela já existente no Conta Azul.
    """
    config = obter_configuracao() or {}
    id_conta_final = conta_id or config.get("conta_financeira_id")
    if not id_conta_final:
        raise Exception("Configure a conta financeira padrão antes de realizar baixas.")

    token = _get_valid_access_token()
    url = f"https://api-v2.contaazul.com/v1/financeiro/eventos-financeiros/parcelas/{parcela_id}/baixa"
    # [ALTERAÇÃO]: Conversão explícita para float para evitar erro de serialização Decimal -> JSON
    payload = {
        "data_pagamento": data_pagamento,
        "composicao_valor": {
            "valor_bruto": float(valor or 0.0),
            "multa": float(multa or 0.0),
            "juros": float(juros or 0.0),
            "desconto": float(desconto or 0.0),
            "taxa": 0.0
        },
        "conta_financeira": id_conta_final,
        "metodo_pagamento": metodo,
        "observacao": f"Baixa automática. Multa: {multa}, Juros: {juros}, Desconto: {desconto}"
    }

    logger.info(
        f"[PAYLOAD BAIXA] Parcela ID: {parcela_id} | Data: {data_pagamento} | "
        f"Composição enviada: Bruto=R${payload['composicao_valor']['valor_bruto']:.2f}, "
        f"Multa=R${payload['composicao_valor']['composicao_valor_multa' if False else 'multa']:.2f}, "
        f"Juros=R${payload['composicao_valor']['juros']:.2f}, "
        f"Desconto=R${payload['composicao_valor']['desconto']:.2f}"
    )
    
    resp = requests.post(url, headers={
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }, json=payload)
    
    if not resp.ok:
        raise Exception(f"Erro na baixa: {resp.status_code} {resp.text}")
        
    return resp.json()

def criar_evento_e_baixar(
    data_vencimento: str,
    valor: float,
    descricao: str,
    nome_cliente: str,
    data_pagamento: str,
    conta_id: str = None,
    categoria_id: str = None,
    parcela_id_existente: str = None,
    referencia_externa: str = None,
    multa: float = 0.0,
    juros: float = 0.0,
    desconto: float = 0.0
) -> str:
    """
    Fluxo completo: se necessário cria a previsão (evento financeiro),
    obtém o parcela_id e realiza a baixa imediatamente.
    Retorna o ID da parcela baixada.
    """
    # 1. Se já temos a parcela, apenas baixa
    if parcela_id_existente:
        realizar_baixa(
            parcela_id=parcela_id_existente,
            data_pagamento=data_pagamento,
            valor=valor,
            conta_id=conta_id,
            multa=multa,
            juros=juros,
            desconto=desconto
        )
        return parcela_id_existente

    # 2. Cria o evento financeiro (modo assíncrono = False para aguardar)
    parcela_id, evento_id = criar_evento_financeiro(
        data_vencimento=data_vencimento,
        valor=valor,
        descricao=descricao,
        nome_cliente=nome_cliente,
        conta_id=conta_id,
        categoria_id=categoria_id,
        modo_async=False,
        referencia_externa=referencia_externa,
        multa=multa,
        juros=juros,
        desconto=desconto
    )

    # 3. Realiza a baixa
    realizar_baixa(
        parcela_id=parcela_id,
        data_pagamento=data_pagamento,
        valor=valor,
        conta_id=conta_id,
        multa=multa,
        juros=juros,
        desconto=desconto
    )
    return parcela_id

def buscar_parcela_por_referencia(token: str, contato_uuid: str, data_vencimento: str, referencia: str) -> Optional[str]:
    """
    Busca no Conta Azul uma parcela de conta a receber cuja descrição contenha a referência informada.
    Utiliza o endpoint de busca com filtros de data de vencimento e cliente.
    Retorna o ID da parcela se encontrada, senão None.
    """
    url = "https://api-v2.contaazul.com/v1/financeiro/eventos-financeiros/contas-a-receber/buscar"
    
    # Parâmetros obrigatórios conforme documentação
    params = {
        "pagina": 1,
        "tamanho_pagina": 100,
        "data_vencimento_de": data_vencimento,
        "data_vencimento_ate": data_vencimento,
    }
    
    # Adiciona filtro por cliente (array)
    # O requests serializará listas como múltiplos parâmetros 'ids_clientes=uuid'
    # Caso a API exija formato diferente (ex.: ids_clientes[]=uuid), ajuste aqui.
    params["ids_clientes[]"] = contato_uuid
    headers = {"Authorization": f"Bearer {token}"}

    resp = requests.get(url, headers=headers, params=params)
    resp.raise_for_status()
    dados = resp.json()
    itens = dados.get("itens", [])
    for item in itens:
        # Verifica se a descrição contém a referência única
        if referencia in item.get("descricao", ""):
            return item["id"]   # ID da parcela (conta a receber)
    return None

def processar_baixa_payment_match(payment_match_id: int, engine, conn=None) -> str:
    """
    Dado um payment_match, localiza o lançamento do Sophia, obtém/cria a parcela
    no Conta Azul e realiza a baixa. Retorna o parcela_id baixado.
    """
    if conn is None:
        # Se não foi fornecida uma conexão, abre uma nova transação
        with engine.begin() as new_conn:
            return _processar_baixa_payment_match_interno(new_conn, payment_match_id)
    else:
        # Usa a conexão transacional já existente
        return _processar_baixa_payment_match_interno(conn, payment_match_id)

def _erro_parcela_inexistente(exc: Exception) -> bool:
    """True se a exceção indica que a parcela não existe mais no Conta Azul."""
    msg = str(exc).lower()
    return any(s in msg for s in (
        "a parcela não foi encontrada",
        "a parcela nao foi encontrada",
        "parcela não encontrada",
        "parcela nao encontrada",
        "not found",
    ))


def _limpar_referencia_ca(
    conn,
    lancamento_codigo: int,
    student_sophia_id: int,
    numero_lancamento: int = None,
) -> None:
    params = {"cod": lancamento_codigo, "sid": student_sophia_id}
    filtro_extra = ""
    if numero_lancamento is not None:
        filtro_extra = " AND numero_lancamento = :nl"
        params["nl"] = numero_lancamento

    conn.execute(
        text(f"""
            UPDATE sophia_lancamento
            SET conta_azul_parcela_id = NULL,
                conta_azul_protocolo  = NULL,
                conta_azul_receita_id = NULL,
                status_envio          = NULL
            WHERE codigo = :cod AND student_sophia_id = :sid {filtro_extra}
        """),
        params,
    )
    
def _processar_baixa_payment_match_interno(conn, payment_match_id: int) -> str:
    """
    Executa toda a lógica de baixa usando a conexão transacional 'conn'.
    Verifica se o Sophia já gerou a receita no CA para evitar duplicidade.
    """
    # 1. Busca os dados do payment_match com lock para evitar concorrência
    pm = conn.execute(
        text("SELECT * FROM payment_match WHERE id = :id FOR UPDATE"),
        {"id": payment_match_id}
    ).first()
    
    logger.info(f"Processando payment_match ID {payment_match_id}: {pm}")
    if not pm:
        raise ValueError("Registro de pagamento não encontrado.")

    lancamento_codigo = pm.lancamento_codigo
    # 2. Obtém conta padrão configurada no banco ou fallback no .env
    config = obter_configuracao()
    conta_id = config.get("conta_financeira_id") if config else os.getenv("CONTA_AZUL_CONTA_FINANCEIRA_PADRAO_ID")
    
    if not conta_id:
        raise ValueError("ID da conta financeira não configurado no banco nem no .env.")
    # 3. VERIFICAÇÃO PRINCIPAL: O Sophia já enviou esse item pro Conta Azul?
    # Pegamos o ID da parcela (UUID) que o script 'cache_sync' guardou.
    if lancamento_codigo is not None:
        ca_id_original = conn.execute(
            text("""SELECT conta_azul_parcela_id FROM sophia_lancamento WHERE codigo = :cod"""),
            {"cod": lancamento_codigo},
        ).scalar()
    else:
        ca_id_original = None
        logger.info(f"payment_match {payment_match_id} sem lancamento_codigo (manual). Rota 2 forçada.")

    # 4. Formatação de Valores e Datas para o Conta Azul
    data_pgto_str = pm.data_pagamento.strftime('%Y-%m-%d') if hasattr(pm.data_pagamento, 'strftime') else str(pm.data_pagamento)
    if pm.data_vencimento:
        data_venc_str = pm.data_vencimento.strftime('%Y-%m-%d') if hasattr(pm.data_vencimento, 'strftime') else str(pm.data_vencimento)
    else:
        data_venc_str = data_pgto_str

    valor_item_bruto = float(pm.valor_previsto if pm.valor_previsto is not None else 0.0)
    multa = float(pm.valor_multa or 0.0)
    juros = float(pm.valor_juros or 0.0)
    desconto = float(pm.valor_desconto or 0.0)

    if valor_item_bruto <= 0.01:
        mensagem = f"payment_match {payment_match_id}: valor_previsto inválido ({valor_item_bruto})."

        db_session = SessionLocal()
        try:
            registrar_log_erro(
                session=db_session,
                servico="processar_baixa_payment_match",
                status_code=422,
                resposta_erro=mensagem,
                payload_enviado={
                    "payment_match_id": payment_match_id,
                    "valor_previsto": valor_item_bruto,
                    "parcela_id": ca_id_original,
                }
            )
        except Exception as log_err:
            logger.error(f"Falha ao gravar log de erro no banco: {log_err}")
        finally:
            db_session.close()

        raise ValueError(mensagem)
    
    ## 5. Formatação da Descrição Legível (Como vai aparecer no financeiro)
    nome_resp_fmt = (pm.nome_responsavel or "N/A").strip().upper()

    if pm.retorno_id is None:
        # Lançamento 100% avulso (sem CNAB, sem Sophia, sem remessa).
        # Respeita o texto digitado pelo operador no botão "Criar Lançamento Avulso".
        descricao_completa = (pm.descricao_pagamento or "Lançamento Avulso").strip().upper()
        item_pago      = descricao_completa   # ← adicionar
        descricao_item = descricao_completa
    else:
        # Item vinculado a um boleto (CNAB) — inclusive os "extras" da aba 2.
        # Mantém o prefixo RESPONSAVEL - NOSSO_NUMERO | ITEM - PARCELA.
        nosso_numero = str(getattr(pm, "nosso_numero", None) or "").strip().lstrip('0') or "S/N"
        descricao_item = pm.descricao_pagamento or "Recebimento Escolar"

        m = re.search(r'(\d+/\d+)\s*$', descricao_item)
        if m:
            parcela = m.group(1)
            item_pago = descricao_item[:m.start()].strip().rstrip('-').strip()
        else:
            parcela = "Parcela única"
            item_pago = descricao_item

        descricao_completa = f"{nome_resp_fmt} - {nosso_numero} | {item_pago} - {parcela}"
    
    # Busca a categoria (Centro de Custo) correta para este item
    categoria_manual = getattr(pm, "categoria_conta_azul_id", None)
    if categoria_manual:
        categoria_id = categoria_manual
        logger.info(f"[CATEGORIA] Usando categoria informada no payment_match: {categoria_id}")
    else:
        categoria_id = (
            obter_categoria_mapeada(item_pago)
            or obter_categoria_mapeada(descricao_item)
            or obter_uuid_categoria_padrao()
        )

    # 6. ROTEAMENTO: Baixa ou Criação + Baixa
    parcela_id_baixada = None
    
    parcela_valida = bool(
        ca_id_original and str(ca_id_original).strip() not in ("", "None", "null")
    )


    if parcela_valida:
        # ROTA 1: O item já foi sincronizado pelo Sophia. Vamos apenas liquidá-lo.
        logger.info(f"Receita encontrada via ERP Sophia (ID: {ca_id_original}). Efetuando apenas a BAIXA.")
        try:
            realizar_baixa(
                parcela_id=ca_id_original,
                data_pagamento=data_pgto_str,
                valor=valor_item_bruto,
                conta_id=conta_id,
                multa=multa,
                juros=juros,
                desconto=desconto
            )
            parcela_id_baixada = ca_id_original
        except Exception as e:
            if not _erro_parcela_inexistente(e):
                logger.warning(f"Baixa falhou para a parcela {ca_id_original}. Detalhes: {e}.")
                raise

            logger.warning(
                f"[PARCELA ORFA] ID {ca_id_original} (lançamento {lancamento_codigo}) "
                f"não existe mais no Conta Azul. Limpando referência local e recriando."
            )
            _limpar_referencia_ca(
                conn,
                lancamento_codigo=lancamento_codigo,
                student_sophia_id=pm.student_sophia_id,     # se existir no payment_match
                numero_lancamento=getattr(pm, "numero_lancamento", None),
            )
            parcela_valida = False
            
    if not parcela_valida:
        # ROTA 2: Item órfão (Pagamento ocorreu antes da sincronização do Sophia)
        logger.info("Receita não encontrada previamente no ERP local. Criando evento financeiro e efetuando a BAIXA.")
        
        # Referência de idempotência para o Conta Azul não duplicar se rodarmos de novo
        if lancamento_codigo:
            referencia = f"ERP-{lancamento_codigo}"
        elif getattr(pm, "remessa_item_id", None):
            referencia = f"REM-{pm.remessa_item_id}"
        else:
            referencia = f"PM-{pm.id}"
        
        # 1) CRIA a receita — o parcela_id é a chave de idempotência.
        #    Chamamos criar_evento_financeiro diretamente (NÃO criar_evento_e_baixar)
        #    para separar create de baixa e garantir persistência entre as duas.
        parcela_id_criada, _ = criar_evento_financeiro(
            data_vencimento=data_venc_str,
            valor=valor_item_bruto,
            descricao=descricao_completa,
            nome_cliente=nome_resp_fmt,
            conta_id=conta_id,
            categoria_id=categoria_id,
            modo_async=False,
            referencia_externa=referencia,
            multa=multa,
            juros=juros,
            desconto=desconto,
        )

        # 2) SALVA IMEDIATAMENTE no banco (antes de qualquer operação que possa falhar).
        #    Se a baixa abaixo falhar, o parcela_id fica persistido e a próxima
        #    execução cai no Fix A (ROTA 1, sem novo POST).
        conn.execute(
            text("""UPDATE payment_match SET conta_azul_receita_id = :caid WHERE id = :id"""),
            {"caid": parcela_id_criada, "id": payment_match_id},
        )
        if lancamento_codigo is not None:
            conn.execute(
                text("""
                    UPDATE sophia_lancamento
                    SET conta_azul_parcela_id = :pid,
                        status_envio = 'ENVIADO'
                    WHERE codigo = :cod
                """),
                {"pid": parcela_id_criada, "cod": lancamento_codigo},
            )

        # 3) Agora tenta BAIXAR (o que pode falhar sem perder o parcela_id).
        realizar_baixa(
            parcela_id=parcela_id_criada,
            data_pagamento=data_pgto_str,
            valor=valor_item_bruto,
            conta_id=conta_id,
            multa=multa,
            juros=juros,
            desconto=desconto,
        )
        parcela_id_baixada = parcela_id_criada

        # Se criamos agora, devolvemos a informação para a Fonte da Verdade do ERP
        if lancamento_codigo is not None:
            ca_id_original = conn.execute(
                text("""SELECT conta_azul_parcela_id FROM sophia_lancamento WHERE codigo = :cod"""),
                {"cod": lancamento_codigo},
            ).scalar()
        else:
            # ITEM MANUAL: a única fonte do parcela_id é o próprio payment_match.
            # Se uma tentativa anterior criou a receita no CA mas falhou na baixa,
            # `conta_azul_receita_id` já está preenchido e devemos REUTILIZAR
            # (ROTA 1 em vez de criar outra parcela).
            ca_id_original = getattr(pm, "conta_azul_receita_id", None)
            if ca_id_original:
                logger.info(
                    f"payment_match {payment_match_id} manual: reutilizando parcela "
                    f"{ca_id_original} de tentativa anterior (ROTA 1)."
                )
            else:
                logger.info(
                    f"payment_match {payment_match_id} manual e sem parcela. ROTA 2 forçada."
                )

    # 7. Finalização: Guarda o ID da baixa final no próprio payment_match
    if parcela_id_baixada:                                  # ← True (uuid não-vazio)
        conn.execute(
            text("UPDATE payment_match SET conta_azul_receita_id = :caid, status = 'CONCILIADO_CONTA_AZUL' WHERE id = :id"),
            {"caid": parcela_id_baixada, "id": payment_match_id}   # ← grava uuid
        )

    return str(parcela_id_baixada)

def obter_parcela_conta_azul(parcela_id: str) -> dict:
    """
    Obtém os dados atuais de uma parcela no Conta Azul.
    Necessário para ler a 'versao' exigida no PATCH.
    """
    token = _get_valid_access_token()
    url = f"https://api-v2.contaazul.com/v1/financeiro/eventos-financeiros/parcelas/{parcela_id}"
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}

    resp = requests.get(url, headers=headers)
    if not resp.ok:
        raise Exception(
            f"Erro ao consultar parcela {parcela_id}: {resp.status_code} {resp.text}"
        )
    return resp.json()

def atualizar_parcela_conta_azul(
    parcela_id: str,
    descricao: str,
    valor_bruto: float,
    valor_liquido: Optional[float] = None,
    multa: float = 0.0,
    juros: float = 0.0,
    desconto: float = 0.0,
    nota: Optional[str] = None, 
    **kwargs
) -> dict:
    """
    Atualiza parcialmente uma parcela existente no Conta Azul (PATCH).
    Obtém automaticamente a 'versao' atual para evitar conflito 409.
    """
    # 1. Lê a versão atual
    parcela_atual = obter_parcela_conta_azul(parcela_id)
    versao_atual = parcela_atual.get("versao")
    if versao_atual is None:
        raise Exception(f"Versão ausente ao consultar parcela {parcela_id}")

    # 2. Calcula valor líquido se não vier pronto
    vl = valor_liquido if valor_liquido is not None else (
        float(valor_bruto) + float(multa) + float(juros) - float(desconto)
    )

    # 3. Monta payload
    payload = {
        "versao": versao_atual,
        "descricao": descricao,
        "nota": nota or descricao,
        "composicao_valor": {
            "valor_bruto": round(float(valor_bruto), 2),
            "valor_liquido": round(float(vl), 2),
            "multa": round(float(multa), 2),
            "juros": round(float(juros), 2),
            "desconto": round(float(desconto), 2),
            "taxa": 0.0,
        },
    }

    # 4. Envia PATCH
    token = _get_valid_access_token()
    url = f"https://api-v2.contaazul.com/v1/financeiro/eventos-financeiros/parcelas/{parcela_id}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }
    resp = requests.patch(url, headers=headers, json=payload)

    # 5. Tratamento de erro com log persistente (mesmo padrão do POST)
    if not resp.ok:
        erro_detalhado = resp.text
        logger.error(
            f"Erro {resp.status_code} no PATCH parcela {parcela_id}: {erro_detalhado}"
        )
        db_session = SessionLocal()
        try:
            registrar_log_erro(
                session=db_session,
                servico="atualizar_parcela_conta_azul",
                status_code=resp.status_code,
                resposta_erro=erro_detalhado,
                payload_enviado=payload,
            )
        except Exception as log_err:
            logger.error(f"Falha ao gravar log de erro no banco: {log_err}")
        finally:
            db_session.close()
        raise Exception(
            f"Erro no PATCH da parcela {parcela_id} ({resp.status_code}): {erro_detalhado}"
        )

    logger.info(f"Parcela {parcela_id} atualizada com sucesso no Conta Azul.")
    return resp.json()