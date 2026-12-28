#!/bin/bash
# 双击这个文件就能启动《别讲了》+ 数据库
cd "$(dirname "$0")" || exit 1

echo "正在启动《别讲了》数据库服务…"
python3 -m flask --app app run --port 8765 &
SERVER_PID=$!

sleep 1
open "http://127.0.0.1:8765"

echo ""
echo "数据库文件：$(pwd)/data/data.db"
echo "关掉这个窗口，或按 Ctrl+C，服务就会停止。"
wait $SERVER_PID
