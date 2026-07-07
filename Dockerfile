# ---- Stage 1: Build ----
FROM python:3.11-slim-bookworm AS builder

WORKDIR /app

# Security updates + build tools
RUN apt-get update && apt-get upgrade -y && \
    apt-get install -y --no-install-recommends gcc g++ cmake && \
    rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md ./
COPY src/ ./src/

# Install into venv (仅安装运行时依赖，不装 dev)
RUN python -m venv /opt/venv && \
    /opt/venv/bin/pip install --no-cache-dir . && \
    # 预下载 embedding 模型（本地 embedding 时需要；失败不阻塞构建）
    /opt/venv/bin/python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('all-MiniLM-L6-v2')" || echo "[WARN] Embedding model pre-download skipped (will download at first run)"

# ---- Stage 2: Runtime ----
FROM python:3.11-slim-bookworm

WORKDIR /app

# Security updates (runtime only)
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*

# Copy venv + code
COPY --from=builder /opt/venv /opt/venv
COPY pyproject.toml ./
COPY src/ ./src/
RUN mkdir -p /app/data

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src

# Non-root user
RUN useradd --create-home --shell /bin/bash octoever && \
    chown -R octoever:octoever /app
USER octoever

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD curl -sf http://localhost:8000/api/v1/health || exit 1

CMD ["/usr/local/bin/python", "-m", "octoever.main"]
