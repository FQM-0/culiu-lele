#!/bin/bash
# 双击启动：本地服务器 + 带代理的 Chrome（给谷歌语音识别用）
cd "$(dirname "$0")" || exit 1

APPD="$HOME/Library/Application Support/io.github.clash-verge-rev.clash-verge-rev"
CFG="$APPD/clash-verge.yaml"
PORT=$(grep -E '^mixed-port:' "$CFG" 2>/dev/null | awk '{print $2}' | tr -d ' ')
[ -z "$PORT" ] && PORT=7897

echo "《别讲了》· 谷歌语音版"
echo "代理端口：$PORT"

if curl -s -m 6 -x "http://127.0.0.1:$PORT" -o /dev/null https://www.google.com/generate_204; then
  echo "✓ 代理可以连上 Google"
else
  echo "✗ 代理连不上 Google：订阅可能过期或节点不可用"
  echo "  请先在 Clash Verge 里更新订阅、选一个可用节点。"
  echo "  现在仍会打开页面，但谷歌语音识别会失败。"
fi

if ! lsof -ti:8765 >/dev/null 2>&1; then
  echo "正在启动本地服务器…"
  python3 -m flask --app app run --port 8765 >/tmp/bjl_server.log 2>&1 &
  sleep 1
fi

echo "打开 Chrome（独立配置，首次需要重新登录账号）…"
open -na "Google Chrome" --args \
  --proxy-server="http://127.0.0.1:$PORT" \
  --user-data-dir="$HOME/Chrome-BJL" \
  "http://127.0.0.1:8765"

echo ""
read -n 1 -s -r -p "按任意键关闭这个窗口…"
echo ""
