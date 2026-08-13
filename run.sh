#!/bin/bash
# OctoEver 一键启动脚本
# 用法: ./run.sh          → 启动服务
#       ./run.sh test     → 运行测试
#       ./run.sh static   → 仅启动前端静态服务器 (不连数据库)

cd "$(dirname "$0")"
PYTHON=$(which python3.11 2>/dev/null)
if [ -z "$PYTHON" ]; then
    echo "❌ 需要 Python 3.11+，未找到 python3.11"
    echo "   安装: brew install python@3.11"
    exit 1
fi
echo "🐍 使用: $PYTHON ($($PYTHON --version))"

if [ "$1" = "test" ]; then
    echo "🧪 运行测试..."
    PYTHONPATH=src $PYTHON -m pytest tests/ -v
elif [ "$1" = "static" ]; then
    echo "🌐 仅启动前端静态服务器 → http://localhost:8080"
    $PYTHON -m http.server 8080 -d src/octoever/static
elif [ "$1" = "install" ]; then
    echo "📦 安装依赖..."
    $PYTHON -m pip install -e ".[dev,docs]" -q
    echo "✅ 完成"
else
    echo ""
    echo "  ╔══════════════════════════════════════════╗"
    echo "  ║       🐙  OctoEver  v0.14.3               ║"
    echo "  ║                                          ║"
    echo "  ║  工作台:    http://localhost:8000          ║"
    echo "  ║  API 文档:  http://localhost:8000/docs     ║"
    echo "  ║  监控大盘:  http://localhost:8000/dashboard ║"
    echo "  ║                                          ║"
    echo "  ║  默认账号:  admin / @staticpw110             ║"
    echo "  ╚══════════════════════════════════════════╝"
    echo ""

    # 自动拉起 Reranker 服务（首次启动需等待模型下载）
    RERANKER_PID=""
    if curl -sf --max-time 2 http://localhost:8002/health > /dev/null 2>&1; then
        echo "🔥 Reranker 服务已在运行: http://localhost:8002"
    else
        echo "🚀 自动启动 Reranker 服务..."
        PYTHONPATH=src $PYTHON -m uvicorn octoever.reranker_service:app --host 0.0.0.0 --port 8002 &
        RERANKER_PID=$!
        echo "   PID=$RERANKER_PID, 等待模型加载..."
        # 等待 reranker 就绪（最长 120s）
        for i in $(seq 1 24); do
            if curl -sf --max-time 2 http://localhost:8002/health > /dev/null 2>&1; then
                echo "✅ Reranker 就绪 (${i}x5s)"
                break
            fi
            sleep 5
        done
    fi
    echo ""

    # 退出时自动清理后台 reranker 进程
    cleanup() {
        if [ -n "$RERANKER_PID" ] && kill -0 "$RERANKER_PID" 2>/dev/null; then
            echo ""
            echo "🛑 关闭 Reranker 服务 (PID=$RERANKER_PID)..."
            kill "$RERANKER_PID"
        fi
    }
    trap cleanup EXIT

    HF_HUB_OFFLINE=1 PYTHONPATH=src $PYTHON -m octoever.main
fi
