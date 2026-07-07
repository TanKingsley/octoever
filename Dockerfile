FROM python:3.11-slim-bookworm

WORKDIR /app

# apt → 阿里云
RUN sed -i 's/deb.debian.org/mirrors.aliyun.com/g' /etc/apt/sources.list.d/debian.sources && \
    apt-get update && apt-get upgrade -y && \
    apt-get install -y --no-install-recommends curl && \
    rm -rf /var/lib/apt/lists/*

COPY . .

# 安装依赖：torch CPU 版 + 项目
# torch CPU 版只能从 pytorch.org 下载 (532MB), 国内较慢但仅此一次，Docker 层缓存后会跳过
RUN pip install --no-cache-dir --default-timeout=120 --retries 5 \
        --index-url https://download.pytorch.org/whl/cpu \
        --trusted-host download.pytorch.org \
        torch && \
    pip install --no-cache-dir --default-timeout=120 --retries 5 \
        -i https://pypi.tuna.tsinghua.edu.cn/simple \
        --trusted-host pypi.tuna.tsinghua.edu.cn \
        .

# 预下载嵌入模型（失败不阻塞构建）
RUN HF_ENDPOINT=https://hf-mirror.com python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('all-MiniLM-L6-v2')" || echo "embedding skip"

RUN useradd octoever && chown -R octoever:octoever /app
USER octoever

EXPOSE 8000
CMD ["python", "-m", "octoever.main"]
