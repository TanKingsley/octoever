FROM python:3.11-slim-bookworm

# 可选 JS 渲染（fetch.render="playwright"）镜像开关：默认关。
# ENABLE_PLAYWRIGHT=1 构建时额外装 playwright + chromium（含系统库，体积 +~300MB）；
# 默认 0 镜像保持精简（playwright 本就不在 requirements，懒加载降级 httpx）。
# 注意：octoever 与 reranker 共用 octoever:latest 镜像名 → 开则两者都有 chromium
#（reranker 不用它，仅占磁盘）。
ARG ENABLE_PLAYWRIGHT=0
# 浏览器装 /opt 而非默认 $HOME/.cache —— 运行时以非 root 的 octoever 用户跑，
# /opt 755 可穿越、目录内再放 a+rwx（chromium 校验/锁文件要写）。镜像不带时此 ENV 惰性无害。
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright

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

# 可选 JS 渲染后端：ENABLE_PLAYWRIGHT=1 才装 playwright + chromium（--with-deps 自动补系统库）。
# 版本 pin 与代码用的 playwright.async_api 基础 API 兼容；升大版本后需重测 render 路径。
RUN if [ "$ENABLE_PLAYWRIGHT" = "1" ]; then \
        pip install --no-cache-dir --default-timeout=120 --retries 5 \
            -i https://pypi.tuna.tsinghua.edu.cn/simple \
            --trusted-host pypi.tuna.tsinghua.edu.cn \
            'playwright==1.49.1' && \
        python -m playwright install --with-deps chromium && \
        chmod -R a+rwx "$PLAYWRIGHT_BROWSERS_PATH"; \
    fi

# 依赖装完再 COPY 源码：此后改代码重建时，上面的依赖层缓存直接命中
COPY . .

# 预下载嵌入模型（失败不阻塞构建；运行时 compose 另有幂等预下载兜底）。
# bge-small-zh = 系统默认；all-MiniLM-L6-v2 = 按库可选的英文向量模型。
RUN HF_ENDPOINT=https://hf-mirror.com python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-small-zh-v1.5'); SentenceTransformer('all-MiniLM-L6-v2')" || echo "embedding skip"

RUN useradd octoever && chown -R octoever:octoever /app
USER octoever

EXPOSE 8000
CMD ["python", "-m", "octoever.main"]
