# ---- deps: comum a dev e build ----
FROM node:20-alpine AS deps
WORKDIR /app
COPY package*.json ./
RUN npm ci

# ---- dev: Vite com hot reload; código vem por bind mount (docker-compose.yml) ----
FROM deps AS dev
EXPOSE 5173
CMD ["npm", "run", "dev"]

# ---- build ----
# Sem ARG/ENV de VITE_*: as variáveis entram em runtime via entrypoint.sh.
FROM deps AS build
COPY . .
RUN npm run build

# ---- prod: nginx (ÚLTIMO estágio = o que o Railway builda por padrão) ----
FROM nginx:1.27-alpine AS prod
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY --from=build /app/dist /usr/share/nginx/html
COPY entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

EXPOSE 80
CMD ["/entrypoint.sh"]
