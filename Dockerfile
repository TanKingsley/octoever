FROM python:3.11-slim-bookworm

WORKDIR /app

# apt → 阿里云
RUN sed -i 's/deb.debian.org/mirrors.aliyun.com/g' /etc/apt/sources.list.d/debian.sources && \
    apt-get update && apt-get upgrade -y && \
    apt-get install -y --no-install-recommends curl && \
    rm -rf /var/lib/apt/lists/*

COPY . .

# 先装 CPU 版 torch，再装其他依赖（禁止 CUDA）
# torch CPU 版只能从 pytorch.org 下载 (532MB), 国内较慢但仅此一次，Docker 层缓存后会跳过
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch && \
    pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple . && \
    HF_ENDPOINT=https://hf-mirror.com python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('all-MiniLM-L6-v2')" || echo "embedding skip"

RUN useradd octoever && chown -R octoever:octoever /app
USER octoever

EXPOSE 8000
CMD ["python", "-m", "octoever.main"]
