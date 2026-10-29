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
    echo "🟢 完成"
else
    echo ""
    echo "  ╔══════════════════════════════════════════╗"
    echo "  ║       🐙  OctoEver  v1.0.0               ║"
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
                echo "🟢 Reranker 就绪 (${i}x5s)"
                break
            fi
            sleep 5
        done
    fi
    echo ""

    # 自动拉起 ASR 语音输入服务（独立侧车，端口 8003）
    # ⚠️ 与 Reranker 有一条**关键区别**：本服务**模型缺失也照常启动**（载入失败记进
    #    /health 的 error）。⇒ 判就绪**不能只看"进程还在"**，得看探针。
    ASR_PID=""
    # ⚠️ 这里刻意**不带 -f**：要问的是"有没有人在听"，不是"就绪了没"。
    #    带 -f 的话，一个**已运行但未就绪**（比如模型没下载）的实例会被判成"没在跑"，
    #    于是再拉一个抢同一个端口 —— 新进程当场死掉，用户看到的是 30 秒后一句"未就绪"。
    if curl -s -o /dev/null --max-time 2 http://localhost:8003/health 2>/dev/null; then
        echo "🎙️  ASR 语音输入服务已在运行: http://localhost:8003"
    else
        echo "🚀 自动启动 ASR 语音输入服务..."
        # 🔴 线程数只能在这里（进程启动**之前**）定：模型载入后再 set 是压不回来的
        #    （见 asr_service.py §线程）。
        # ⚠️ 绑 127.0.0.1 而不是 Reranker 那样的 0.0.0.0 —— 本侧车**没有任何鉴权**，
        #    调用方是同一台机器上的主进程，没有理由对外开一个口子。
        OMP_NUM_THREADS="${ASR_NUM_THREADS:-4}" PYTHONPATH=src $PYTHON \
            -m uvicorn octoever.asr_service:app --host 127.0.0.1 --port 8003 &
        ASR_PID=$!
        echo "   PID=$ASR_PID, 等待模型加载..."
        # 等就绪（最长 30s）。🔴 判据直接读 body 里的 `ready`，而不是只靠 `curl -sf`：
        #    未就绪时 /health 回 503 ⇒ 退出码**现在**确实也对，但那是它的**派生**结论；
        #    这里读的是源头，不依赖"那条派生规则将来不被改掉"。
        #    （2026-10-07 当场实测：模型在/不在两种情况，两种判据结论一致。）
        ASR_OK=""
        for i in $(seq 1 6); do
            if curl -s --max-time 2 http://localhost:8003/health 2>/dev/null \
                | $PYTHON -c 'import json,sys; sys.exit(0 if json.load(sys.stdin).get("ready") else 1)' 2>/dev/null; then
                echo "🟢 ASR 就绪 (${i}x5s)"
                ASR_OK=1
                break
            fi
            sleep 5
        done
        if [ -z "$ASR_OK" ]; then
            echo "⚠️  ASR 未就绪 —— 语音输入不可用（多半是模型没下载，原因见 /health 的 error）"
        fi
    fi
    echo ""

    # 退出时自动清理后台进程
    cleanup() {
        if [ -n "$RERANKER_PID" ] && kill -0 "$RERANKER_PID" 2>/dev/null; then
            echo ""
            echo "🛑 关闭 Reranker 服务 (PID=$RERANKER_PID)..."
            kill "$RERANKER_PID"
        fi
        if [ -n "$ASR_PID" ] && kill -0 "$ASR_PID" 2>/dev/null; then
            echo "🛑 关闭 ASR 服务 (PID=$ASR_PID)..."
            kill "$ASR_PID"
        fi
    }
    trap cleanup EXIT

    HF_HUB_OFFLINE=1 PYTHONPATH=src $PYTHON -m octoever.main
fi
