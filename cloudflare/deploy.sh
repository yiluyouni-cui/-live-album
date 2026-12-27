#!/usr/bin/env bash
# 直播相册 · Cloudflare Workers 一键部署
# 用法：
#   export CF_API_TOKEN="Cloudflare API Token"
#   export ADMIN_PASS="审核台口令"
#   export GITHUB_TOKEN="GitHub 最小权限令牌"
#   bash cloudflare/deploy.sh
# 说明：所有凭据只经环境变量与 stdin 传递，绝不写入仓库文件。
set -euo pipefail
cd "$(dirname "$0")"

: "${CF_API_TOKEN:?请先设置 CF_API_TOKEN}"
: "${ADMIN_PASS:?请先设置 ADMIN_PASS}"
: "${GITHUB_TOKEN:?请先设置 GITHUB_TOKEN}"

API="https://api.cloudflare.com/client/v4"
AUTH="Authorization: Bearer ${CF_API_TOKEN}"

if [ -z "${CF_ACCOUNT_ID:-}" ]; then
  ACCOUNT_ID=$(curl -sS -H "$AUTH" "$API/accounts" \
    | python3 -c 'import sys,json; d=json.load(sys.stdin); print(d["result"][0]["id"] if d.get("success") and d.get("result") else "")')
  [ -n "$ACCOUNT_ID" ] || { echo "获取 Cloudflare 账号 ID 失败，请检查令牌权限"; exit 1; }
else
  ACCOUNT_ID="$CF_ACCOUNT_ID"
fi
echo "Cloudflare 账号 ID: ${ACCOUNT_ID:0:6}…"

# 创建或复用 KV namespace
KV_ID=$(curl -sS -H "$AUTH" "$API/accounts/$ACCOUNT_ID/storage/kv/namespaces" \
  | python3 -c 'import sys,json; d=json.load(sys.stdin); print(next((x["id"] for x in d.get("result",[]) if x.get("title")=="live-album-inbox"), ""))')
if [ -z "$KV_ID" ]; then
  KV_ID=$(curl -sS -X POST -H "$AUTH" -H "Content-Type: application/json" \
    -d '{"title":"live-album-inbox"}' "$API/accounts/$ACCOUNT_ID/storage/kv/namespaces" \
    | python3 -c 'import sys,json; d=json.load(sys.stdin); print(d["result"]["id"] if d.get("success") else "")')
  [ -n "$KV_ID" ] || { echo "创建 KV 失败，请检查令牌是否含 Workers KV Storage:Edit 权限"; exit 1; }
  echo "已创建 KV namespace live-album-inbox"
else
  echo "复用已有 KV namespace live-album-inbox"
fi

python3 - "$KV_ID" <<'PY'
import sys, re
p = 'wrangler.toml'
s = open(p, encoding='utf-8').read()
s = re.sub(r'id\s*=\s*"[^"]*"', 'id = "' + sys.argv[1] + '"', s)
open(p, 'w', encoding='utf-8').write(s)
PY

export CLOUDFLARE_API_TOKEN="$CF_API_TOKEN"
export CLOUDFLARE_ACCOUNT_ID="$ACCOUNT_ID"

npx -y wrangler@latest deploy --config wrangler.toml

for pair in \
  "ADMIN_PASS:${ADMIN_PASS}" \
  "GITHUB_TOKEN:${GITHUB_TOKEN}" \
  "GITHUB_OWNER:${GITHUB_OWNER:-yiluyouni-cui}" \
  "GITHUB_REPO:${GITHUB_REPO:--live-album}" \
  "GITHUB_BRANCH:${GITHUB_BRANCH:-main}"; do
  name="${pair%%:*}"
  value="${pair#*:}"
  printf '%s' "$value" | npx -y wrangler@latest secret put "$name" --config wrangler.toml
done
if [ -n "${UPLOAD_PASS:-}" ]; then
  printf '%s' "$UPLOAD_PASS" | npx -y wrangler@latest secret put UPLOAD_PASS --config wrangler.toml
fi

echo "部署完成。上传页: https://live-album-upload.<你的workers子域>.workers.dev/"
echo "审核台: 同上地址加 /admin"
