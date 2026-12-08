# CONTEXTO_HISTORICO.md — Decisões e armadilhas

> Leia só quando precisar. `CLAUDE.md` tem as regras operacionais.

---

## 1. Migração Streamlit → React+FastAPI

**Por quê**: Streamlit tem UX ruim para o diretor (não é app, é dashboard de dados). O `app.py` antigo **não é mais o foco**. A migração é faseada: backend (FastAPI) primeiro, frontend (React) depois.

**O que foi preservado**: toda a lógica de integração com o Conta Azul (`conta_azul.py`, `conta_azul_receitas.py`) — será **reutilizada** pelo sync do Eskolare.

---

## 2. OAuth do Conta Azul — armadilhas

- `refresh_token` é **rotacionado** a cada renovação. Se o `_save_credentials` falhar após o refresh, o token novo é perdido e o antigo é invalidado → **refazer OAuth manual**.
- `ContaAzulAuthError` é levantada em falha permanente.
- Cache em RAM (`_CACHED_ACCESS_TOKEN`) + advisory lock no Postgres (`pg_try_advisory_lock`) para evitar refresh concorrente.
- `AUTHORIZATION_URL` deprecated (`login.contaazul.com/#/oauth/authorize`) **ainda funciona** para a conta da escola. Manter até parar.
- `ACCESS_TOKEN=""` no `.env` é lixo — remover.

---

## 3. Eskolare — armadilhas

- **`whoami` não existe**: a API não tem endpoint de teste de autenticação. Smoke test correto: `GET accounts/customers/?site=SEU_SLUG&limit=1`.
- **Site slug é do SELLER, não da instituição**: `colegio-nossa-senhora-das-gracas-ms` (funciona) ≠ `nossasenhoradasgracas-ms` (subdomain, só informativo).
- **Vínculo customer ↔ student é N+1**: `GET accounts/students/` (List Students) **não** traz `site_profile`. O único caminho é `customers → customers/{uid}/students/`. São ~296 requests para 296 customers. Com `sleep(0.2)`, ~60s. Aceitável para cron 3×/dia.
- **`order.customer_name` / `order.student_name` não vêm no payload**: vêm `customer_uid` / `student_uid`. Os nomes precisam ser resolvidos via JOIN com `eskolare_customers` / `eskolare_students`.

---

## 4. Frontend — armadilhas

- **`entrypoint.sh` precisa chamar `/docker-entrypoint.sh nginx`**: se chamar `nginx` direto, o `envsubst` não roda, o `default.conf` fica sem `try_files`, e o SPA fallback quebra (rotas como `/login` retornam 404).
- **SPA fallback**: `try_files $uri $uri/ /index.html` no `nginx.conf.template`. Sem isso, toda rota do React Router retorna 404.

---

## 5. Bugs que já aconteceram (e como foram corrigidos)

| Bug | Causa | Correção |
|---|---|---|
| `404` no `/sync/customers` | Prefixo duplicado (`/api/integrations/eskolare/` no `client.get`) | Passar só `accounts/customers/` |
| `404` no `/login` (SPA) | `nginx.conf.template` sem `try_files` | Adicionar `try_files $uri $uri/ /index.html` |
| `envsubst` não rodava | `entrypoint.sh` chamava `nginx` direto | Chamar `/docker-entrypoint.sh nginx` |
| `try_files` não funcionava | `docker compose up` sem `--build` não recompila a imagem | `docker compose build --no-cache` |
| `port already allocated` | Container antigo segurando a porta 8000 | `docker stop <nome_do_container_antigo>` |
| `Forbidden use of secret API key` | `service_role` key no frontend | Trocar para `publishable`/`anon` |
| `NameError: User` no `useAuth.ts` | `User` não importado | `import type { User, Session }` |
| JWT `ES256` rejeitado | `require_auth` validava com `algorithms=["HS256"]` | Usar `supabase.auth.get_user()` (valida os dois) |

---

## 6. Decisões de design

- **`eskolare_customers` separado de `student_responsible`**: `student` tem `sophia_id` obrigatório. Customer do Eskolare não cabe lá. O Conta Azul recebe contato + descrição — não precisa do `student` do Sophia.
- **`SessionLocal` nos repositórios**: sync roda em CLI/cron, não só em endpoint. `with SessionLocal()` é autossuficiente.
- **SSE e não WebSocket**: progresso é unidirecional (servidor → cliente). WebSocket seria overkill.
- **SQLAlchemy (não `supabase-py`)**: PostgREST não tem `ON CONFLICT` explícito nem transações. SQLAlchemy é o padrão do projeto.