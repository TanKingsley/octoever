#!/bin/bash
# NL2SQL 一键启动脚本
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
    $PYTHON -m pip install -e ".[dev]" -q
    echo "✅ 完成"
else
    echo ""
    echo "  ╔══════════════════════════════════════════╗"
    echo "  ║       🐙  OctoEver  v0.11.12               ║"
    echo "  ║                                          ║"
    echo "  ║  工作台:    http://localhost:8000          ║"
    echo "  ║  API 文档:  http://localhost:8000/docs     ║"
    echo "  ║  监控大盘:  http://localhost:8000/dashboard ║"
    echo "  ║                                          ║"
    echo "  ║  默认账号:  admin / admin123               ║"
    echo "  ╚══════════════════════════════════════════╝"
    echo ""

    # 下载 reranker 模型（缺失时自动下载）
    RERANKER_DIR="data/models/bge-reranker-base"
    if [ ! -f "$RERANKER_DIR/model.safetensors" ]; then
        echo "⬇️  下载 Reranker 模型: bge-reranker-base (~1.1GB)..."
        $PYTHON -c "
from huggingface_hub import snapshot_download
snapshot_download('BAAI/bge-reranker-base',
    local_dir='$RERANKER_DIR',
    ignore_patterns=['*.bin','*.md','.git*','*.py','onnx/*'])
" && echo "✅ 下载完成" || echo "⚠️  Reranker 下载失败，精排功能不可用"
    fi
    echo ""

    HF_HUB_OFFLINE=1 PYTHONPATH=src $PYTHON -m octoever.main
fi
