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
    echo "  ║                                        ║"
    echo "  ║  工作台:    http://localhost:8000        ║"
    echo "  ║  API 文档:  http://localhost:8000/docs   ║"
    echo "  ║  监控大盘:  http://localhost:8000/dashboard ║"
    echo "  ║                                        ║"
    echo "  ║  默认账号:  admin / admin123            ║"
    echo "  ╚══════════════════════════════════════════╝"
    echo ""
    HF_HUB_OFFLINE=1 PYTHONPATH=src $PYTHON -m octoever.main
fi
