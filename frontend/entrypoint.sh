#!/bin/sh
set -eu

# Gera env-config.js
cat > /usr/share/nginx/html/env-config.js <<EOF
window.__ENV__ = {
  VITE_SUPABASE_URL: "${VITE_SUPABASE_URL:-}",
  VITE_SUPABASE_KEY: "${VITE_SUPABASE_KEY:-}",
  VITE_API_URL: "${VITE_API_URL:-}"
};
EOF

echo "[entrypoint] env-config.js gerado:"
cat /usr/share/nginx/html/env-config.js

# ⬇️ ESTA LINHA É A CHAVE: chama o entrypoint oficial do nginx,
# que por sua vez executa /docker-entrypoint.d/*.sh (incluindo envsubst)
exec /docker-entrypoint.sh nginx -g 'daemon off;'