# 代码沙箱 sidecar 镜像（设计稿 `docs/agent-compute-sandbox-design.md` §4.3）。
#
# ⛔ 不要把 pandas/numpy 装进主应用镜像：它们是**沙箱执行体**的依赖，
#    主服务只需要通过 unix socket 对话（见 `src/octoever/agent/sandbox.py`）。
#
# 构建：docker compose build sandbox
# 只改 `sandbox_server.py` 不需要重建 —— compose 把它只读挂进来了。

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# 版本钉死（与主仓 Python 3.11 对齐）。升级时**同时**复核 numpy 与 pandas 的兼容矩阵。
#
# 🔴 索引源：走 compose 构建时，`docker-compose.yml` 的 `sandbox.build.args` 会传进来，
#    默认是清华源 —— 直连 pypi.org 时 numpy 那条索引请求常常超时，pip 报
#    `Could not find a version ... (from versions: none)`（看着像版本冲突，其实是拉不到）。
#    改源：SANDBOX_PIP_INDEX_URL=https://pypi.org/simple docker compose build sandbox
#    单独 docker build 时（不经 compose）用本文件的默认值，需要时自己带 --build-arg：
#      docker build -f sandbox/Dockerfile --build-arg \
#        PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple -t octoever-sandbox:py311 .
ARG PIP_INDEX_URL=https://pypi.org/simple
RUN pip install --no-cache-dir --index-url "$PIP_INDEX_URL" \
        "pandas==2.2.3" "numpy==1.26.4"

# 兜底副本：compose 会用只读挂载覆盖它；单独 `docker run` 这个镜像时也能起。
COPY src/octoever/agent/sandbox_server.py /opt/sandbox/sandbox_server.py

WORKDIR /work

# --uid 10001 与 compose 注释一致：server 以 root 起，每个执行体降到这个 uid。
# --clear-tmp 只在容器里用（本机跑会删掉自己 /tmp 下的文件）。
CMD ["python", "/opt/sandbox/sandbox_server.py", \
     "--socket", "/run/sandbox/sandbox.sock", \
     "--work", "/work", \
     "--uid", "10001", \
     "--clear-tmp", \
     "-v"]
