FROM python:3.11-slim-bookworm

WORKDIR /app

# apt → 阿里云
RUN sed -i 's/deb.debian.org/mirrors.aliyun.com/g' /etc/apt/sources.list.d/debian.sources && \
    apt-get update && apt-get upgrade -y && \
    apt-get install -y --no-install-recommends curl && \
    rm -rf /var/lib/apt/lists/*

COPY . .

# 安装依赖：清华源为主，pytorch.org CPU 为辅
# 这样 torch 的依赖 sympy/networkx 等从清华源下载，只有 torch 本体走 pytorch.org
RUN pip install --no-cache-dir --default-timeout=120 --retries 5 \
        -i https://pypi.tuna.tsinghua.edu.cn/simple \
        --extra-index-url https://download.pytorch.org/whl/cpu \
        --trusted-host pypi.tuna.tsinghua.edu.cn \
        --trusted-host download.pytorch.org \
        torch && \
    pip install --no-cache-dir --default-timeout=120 --retries 5 \
        -i https://pypi.tuna.tsinghua.edu.cn/simple \
        --extra-index-url https://download.pytorch.org/whl/cpu \
        --trusted-host pypi.tuna.tsinghua.edu.cn \
        --trusted-host download.pytorch.org \
        .

# 预下载嵌入模型（失败不阻塞构建）
RUN HF_ENDPOINT=https://hf-mirror.com python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('all-MiniLM-L6-v2')" || echo "embedding skip"

# 预下载 reranker 模型（失败不阻塞构建）
RUN HF_ENDPOINT=https://hf-mirror.com python -c "\
from huggingface_hub import snapshot_download; \
snapshot_download('BAAI/bge-reranker-base', \
    local_dir='data/models/bge-reranker-base', \
    ignore_patterns=['*.bin','*.md','.git*','*.py','onnx/*'])" || echo "reranker skip"

RUN useradd octoever && chown -R octoever:octoever /app
USER octoever

EXPOSE 8000
CMD ["python", "-m", "octoever.main"]
