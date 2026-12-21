#!/usr/bin/env bash
set -euo pipefail
BASE=${1:-http://127.0.0.1:8000}
TOKEN=$(curl -fsS "$BASE/api/eval/token" -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}' |
  python3 -c 'import json,sys;print(json.load(sys.stdin)["token"])')
inspect_tool(){
 npx --yes @modelcontextprotocol/inspector@2.20.0 --cli "$BASE/mcp" --transport http --header "Authorization: Bearer $TOKEN" "$@"
}
inspect_tool --method tools/list | python3 -c 'import sys,json;print([t["name"] for t in json.load(sys.stdin)["tools"]])'
inspect_tool --method tools/call --tool-name add_to_cart --tool-arg dish_id=D0001
inspect_tool --method tools/call --tool-name preview_order |
 python3 -c 'import json,sys; d=json.load(sys.stdin)["structuredContent"];assert d["confirmation_id"] and d["cart"]["total"]==343;print("Preview verified. No order placed.")'
