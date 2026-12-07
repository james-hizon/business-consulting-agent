#!/bin/bash
# One-off Cloud Run deploy script — sources secrets locally and passes them
# straight into gcloud without ever printing them to stdout. Not meant to be
# committed with real values; safe to keep since it only references env var
# names, never literal secrets.
set -euo pipefail
cd "$(dirname "$0")/.."

set -a
source .env.local
set +a
# API_KEY must match what Vercel's proxy sends (CONSULT_B_API_KEY there).
# Do NOT pull that value from Vercel: `vercel env add` (non-interactive)
# creates the var as type "Sensitive", which Vercel never allows reading
# back via `env pull`/`env ls` — a pull here always silently returns empty,
# which previously overwrote a correctly-working key with "" on every
# redeploy. Instead, --env-vars-file below replaces the FULL env var set for
# the new revision, so carry forward whatever Cloud Run already has right
# now (set independently via `gcloud run services update --update-env-vars`
# when the key itself needs to change) rather than sourcing it from Vercel.
EXISTING_API_KEY=$(gcloud run services describe consult-b --region us-central1 --format=json 2>/dev/null \
  | python3 -c "import json,sys
try:
    envs = json.load(sys.stdin)['spec']['template']['spec']['containers'][0]['env']
    print(next((e.get('value','') for e in envs if e['name']=='API_KEY'), ''))
except Exception:
    print('')")

ENV_FILE=$(mktemp /tmp/gcr-env-XXXXXX.yaml)
trap 'rm -f "$ENV_FILE"' EXIT

cat > "$ENV_FILE" <<EOF
GROQ_API_KEY: "${GROQ_API_KEY}"
GEMINI_API_KEY: "${GEMINI_API_KEY:-}"
OPENROUTER_API_KEY: "${OPENROUTER_API_KEY:-}"
SUPABASE_URL: "${NEXT_PUBLIC_SUPABASE_URL:-${SUPABASE_URL:-}}"
SUPABASE_SERVICE_ROLE_KEY: "${SUPABASE_SERVICE_ROLE_KEY:-}"
STRIPE_RESTRICTED_API_KEY: "${STRIPE_RESTRICTED_API_KEY:-}"
STRIPE_WEBHOOK_SECRET: "${STRIPE_WEBHOOK_SECRET:-}"
STRIPE_PRO_MONTHLY_PRICE_ID_297: "${STRIPE_PRO_MONTHLY_PRICE_ID_297:-}"
STRIPE_PRO_MONTHLY_PRICE_ID_397: "${STRIPE_PRO_MONTHLY_PRICE_ID_397:-}"
STRIPE_PRO_MONTHLY_PRICE_ID_497: "${STRIPE_PRO_MONTHLY_PRICE_ID_497:-}"
STRIPE_GROWTH_MONTHLY_PRICE_ID_497: "${STRIPE_GROWTH_MONTHLY_PRICE_ID_497:-}"
STRIPE_GROWTH_MONTHLY_PRICE_ID_797: "${STRIPE_GROWTH_MONTHLY_PRICE_ID_797:-}"
STRIPE_GROWTH_MONTHLY_PRICE_ID_997: "${STRIPE_GROWTH_MONTHLY_PRICE_ID_997:-}"
STRIPE_MAX_MONTHLY_PRICE_ID_10000: "${STRIPE_MAX_MONTHLY_PRICE_ID_10000:-}"
STRIPE_MAX_MONTHLY_PRICE_ID_20000: "${STRIPE_MAX_MONTHLY_PRICE_ID_20000:-}"
STRIPE_MAX_MONTHLY_PRICE_ID_30000: "${STRIPE_MAX_MONTHLY_PRICE_ID_30000:-}"
AZURE_FOUNDRY_KEY: "${AZURE_FOUNDRY_KEY:-}"
AZURE_OPENAI_ENDPOINT: "${AZURE_OPENAI_ENDPOINT:-}"
AZURE_DEFAULT_DEPLOYMENT: "${AZURE_DEFAULT_DEPLOYMENT:-}"
AZURE_COMPLEX_DEPLOYMENT: "${AZURE_COMPLEX_DEPLOYMENT:-}"
API_KEY: "${EXISTING_API_KEY}"
ALLOWED_ORIGINS: "https://www.provensuccess.ai,https://provensuccess.ai,http://localhost:3000"
EOF

gcloud run deploy consult-b \
  --source consult-b \
  --region us-central1 \
  --allow-unauthenticated \
  --min-instances=0 \
  --max-instances=3 \
  --memory=1Gi \
  --cpu=1 \
  --cpu-boost \
  --timeout=120 \
  --env-vars-file="${ENV_FILE}"
