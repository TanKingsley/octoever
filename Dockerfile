FROM python:3.11-slim-bookworm

WORKDIR /app

# apt → 阿里云
RUN sed -i 's/deb.debian.org/mirrors.aliyun.com/g' /etc/apt/sources.list.d/debian.sources && \
    apt-get update && apt-get upgrade -y && \
    apt-get install -y --no-install-recommends \
        curl \
        # RapidOCR 依赖的 OpenCV 需要这些系统库；精简镜像缺了会在运行时报
        # "libxcb.so.1 / libGL.so.1 / libgthread-2.0.so.0: cannot open shared object file"
        libgl1 \
        libglib2.0-0 \
        libxcb1 \
        libsm6 \
        libxext6 \
        libxrender1 \
        libgomp1 \
        && \
    rm -rf /var/lib/apt/lists/*

# 只 COPY 依赖清单，让依赖安装层独立缓存：改代码不会触发 torch/依赖重装
COPY requirements.txt .

# 安装依赖：服务器无 GPU，torch 必须装 CPU-only 版，避免拉取几 GB 的 CUDA/nvidia 依赖。
# 关键：torch 用 --index-url 指向 pytorch CPU 索引（不能是 extra-index-url），
#       否则 pip 会同时看到清华源(PyPI 镜像)的 CUDA 版 torch 而误装，导致构建极慢。
RUN pip install --no-cache-dir --default-timeout=120 --retries 5 \
        --index-url https://download.pytorch.org/whl/cpu \
        --extra-index-url https://pypi.tuna.tsinghua.edu.cn/simple \
        --trusted-host pypi.tuna.tsinghua.edu.cn \
        --trusted-host download.pytorch.org \
        torch==2.13.0 && \
    pip install --no-cache-dir --default-timeout=120 --retries 5 \
        -i https://pypi.tuna.tsinghua.edu.cn/simple \
        --trusted-host pypi.tuna.tsinghua.edu.cn \
        -r requirements.txt

# 依赖装完再 COPY 源码：此后改代码重建时，上面的依赖层缓存直接命中
COPY . .

# 预下载嵌入模型（失败不阻塞构建；运行时 compose 另有幂等预下载兜底）。
# bge-small-zh = 系统默认；all-MiniLM-L6-v2 = 按库可选的英文向量模型。
RUN HF_ENDPOINT=https://hf-mirror.com python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-small-zh-v1.5'); SentenceTransformer('all-MiniLM-L6-v2')" || echo "embedding skip"

RUN useradd octoever && chown -R octoever:octoever /app
USER octoever

EXPOSE 8000
CMD ["python", "-m", "octoever.main"]
