# node / bun 的来源镜像（都只为多阶段 COPY 存在，见下面「STDIO MCP 的运行时」）。
# 放在最前：`ARG` 只有紧邻 `FROM` 才生效。可用 `NODE_IMAGE` / `BUN_IMAGE` 覆盖（内网 registry）。
ARG NODE_IMAGE=node:20-bookworm-slim
# ⚠️ `oven/bun:1-debian` 的基底是 **debian:trixie**（比本镜像的 bookworm 更新）—— 这不要紧：
#    我们只 COPY 它 `/usr/local/bin/bun` 那**一个二进制**，而它是 bun 官方**同一个 release
#    压缩包**里的东西（与来源发行版无关），官方口径最低 glibc **2.26** ≪ bookworm 的 2.36。
# 🔴 但"COPY 个二进制就与基底无关"这句话**只对 glibc 下限成立**：bun 是动态链接 glibc 的，
#    哪天官方把下限抬过 2.36，症状是容器里 `bun --version` 报 `GLIBC_x.yz not found`
#    （🔴 **构建期不报**，因为只是被复制）⇒ 那时换一个 bookworm 基底的 bun 镜像，或退回 musl 版。
# ⚠️ 这个 tag 随上游**浮动**（`1-debian` 是 `1` 的别名，基底已从 bookworm 换过一次）：要完全
#    可复现就 pin 成 `oven/bun:<版本>-debian`（与 `NODE_IMAGE` 同风格，默认都只锁到主版本）。
ARG BUN_IMAGE=oven/bun:1-debian
FROM ${NODE_IMAGE} AS node_src
FROM ${BUN_IMAGE} AS bun_src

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
        # git：stdio MCP 的**隐藏二级依赖**（~40MB）。`npx github:user/repo`、
        # `uvx --from git+https://…` 这两类启动方式都要它去 clone；镜像不带时
        # npm/pip 会抛一条**长得像网络故障**的错（"git: not found" 或 registry 404）。
        # ⛔ 不要为了省体积删掉：平台白名单里 npx/uvx/uv 都在，它们随时会要 git。
        git \
        # 🔴 备份链路的一环（P0-2）：`background.run_backup` 在**本容器内**起
        #    `scripts/backup.py` 子进程，导 MySQL 靠 `shutil.which("mysqldump")`。
        #    镜像不带 ⇒ 每天那份"成功"的备份里只有 data/ tar、**两个库一个字节都没有**，
        #    而退出码仍是 0（`_dump_db` 返回 None 被当成"跳过"）—— 全线绿着，恢复那天才发现。
        #    ⚠️ bookworm 的 `default-mysql-client` 实际是 **mariadb-client**：对 MySQL 8.0
        #    的常规 dump/restore 可用；真撞上兼容性问题，它会以非 0 退出、被 backup.py
        #    记成"不完整"并返回 1，⛔ 不会再静默。下面的 `--version` 是**构建期**断言：
        #    哪天包名变了或被人顺手删掉，镜像直接构建失败，而不是等到恢复那天。
        default-mysql-client \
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
    mysqldump --version && mysql --version && \
    rm -rf /var/lib/apt/lists/*

# ═══ STDIO MCP 的运行时：node 20 + npm/npx + bun/bunx + uv/uvx（2026-09-30）═══
# 社区里 90% 的开源 MCP server 只有 STDIO 传输，启动方式就是 `npx …` / `uvx …` /
# `bunx …` ⇒ 这几个运行时必须在**出厂镜像**里，否则"接入社区工具"要先自己改镜像。
#
# 🔴 判据不是"社区常不常用"，而是 `mcp_ext/config_store._STDIO_COMMANDS` 那张白名单：
#    白名单里有、镜像里没有的命令 ⇒ 用户看到的是 `FileNotFoundError`
#    （2026-09-30 用户报障 yfinance-mcp 的原文），而"没装"与"配错了"在界面上长得一样。
#    ⇒ **改任一边都要回头改另一边**（现状对齐：npx/npm/node/python/python3 由基底自带；
#      bun/bunx 来自下面的 `bun_src`；uv/uvx 来自下面的 pip）。
# ⚠️ 唯一**刻意**留着的缺口是 `deno`：它不在白名单里（配了也在保存时被挡），
#    所以镜像不装它 —— 宁可"保存时就报"，也不要"存下了、调用时才 FileNotFoundError"。
#
# ⛔ **刻意没有构建期开关**（没有 `ENABLE_STDIO_MCP` 这种东西）：`COPY --from` 不是
#    条件指令，"改了也不变"的开关比没有更坏 —— 后来者会以为设 0 能省掉这 ~110MB。
#    真正的开关在**运行期**：`MCP_EXT_STDIO_ENABLED=false`（见 `config.py`）。
# ⛔ **别改成 apt / NodeSource**：bookworm 的 apt node 是 18.x，而多个主流 MCP server
#    声明 `engines: node>=20` ⇒ 硬失败，且报错长得像网络故障。
# ⛔ **更别写成 `COPY --from=node_src /usr/local /usr/local`**：本镜像的 python 也住在
#    `/usr/local`，整体覆盖会把 python 打掉（构建照样"成功"，容器起不来）。
COPY --from=node_src /usr/local/bin/node /usr/local/bin/node
COPY --from=node_src /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -sf ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm && \
    ln -sf ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx

# bun / bunx：白名单里有它俩，而 Debian 基底与 node 镜像都不带 ⇒ `bunx some-mcp` 会直接
# FileNotFoundError。⛔ 别改成 `npm i -g bun`（那是把 bun 当 JS 包，多一层 node 依赖、
# 版本随 npm 漂移）；⛔ 也别 `curl … | bash`（构建期不可复现、且依赖外网脚本）。
# `bunx` 在 bun 官方发行版里**就是 bun 的软链**（bun 按 argv[0] 分派），故这里手建软链，
# 只 COPY 那一个二进制（COPY 软链会原样搬链接，反而不如自己建确定）。
COPY --from=bun_src /usr/local/bin/bun /usr/local/bin/bun
RUN ln -sf /usr/local/bin/bun /usr/local/bin/bunx

# uv / uvx：Python 系的 stdio MCP 多用 `uvx <pkg>` 起。走 pip（与 playwright 那段同形），
# 落在 `/usr/local/bin` ⇒ 非 root 的 octoever 用户可读可执行。
RUN pip install --no-cache-dir --default-timeout=120 --retries 5 \
        -i https://pypi.tuna.tsinghua.edu.cn/simple \
        --trusted-host pypi.tuna.tsinghua.edu.cn \
        uv

# ⛔ **绝不在镜像里设全局 `ENV HOME`**（想给 npx/uvx 一个可写的缓存目录也不行）：
#    那会连 HF / sentence-transformers 的模型缓存目录一起搬走 ⇒ 上面预下载的
#    embedding 模型全部失效、运行时重新下 2GB。HOME 由 Python 侧**只给子进程**注入
#    （`mcp_ext/loader._stdio_params`）。
# 🔴 也**别指望镜像里的 `ENV` 能帮到子进程**：stdio 子进程的环境是被**裁剪**过的
#    （SDK 只透传 HOME/LOGNAME/PATH/SHELL/TERM/USER 六个），镜像里设的 `NPM_CONFIG_*`
#    之类**压根不会到达** npx/uvx。要让子进程带镜像源/持久 HOME，唯一的通道是运行期的
#    `MCP_EXT_STDIO_ENV`（见 `.env.example` 与 compose）—— 它由上面那个函数合并进子环境。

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

# 🔴 中文字体：slim 基底里**一个中文字体都没有**（`fc-list :lang=zh` 为空）⇒ 浏览器排版出来的
# 长图与 PDF 里中文全是豆腐块，而且**不报错**（浏览器只是找不到字形）。只随浏览器一起装：
# 没有 chromium 时这两个格式本来就走不了浏览器。
RUN if [ "$ENABLE_PLAYWRIGHT" = "1" ]; then \
        apt-get update && \
        apt-get install -y --no-install-recommends fonts-noto-cjk && \
        rm -rf /var/lib/apt/lists/*; \
    fi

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

# ⛔ **刻意不在构建期预下载嵌入模型**（这里原先有一行 `RUN HF_ENDPOINT=… SentenceTransformer(…)`）。
#    它下到了运行期**永远读不到**的地方：构建期跑在 `USER octoever` 之前（= root）、又不带
#    `HF_HOME` ⇒ 模型落在 `/root/.cache/huggingface`；而运行期 compose 给的是
#    `HF_HOME=/app/data/huggingface`、进程是 non-root ⇒ 那份缓存一辈子不会被读，白占约 180MB
#    镜像层 + 构建时白等一轮下载（远端失败还被末尾的 `|| echo` 吞掉，所以从来没报过错）。
# ⚠️ 也别指望"把 HF_HOME 指过去"能修好：运行期 `./data:/app/data` 的 bind mount 会把它整个盖掉。
# ✅ 真正管用的预下载是 compose 里那条**幂等启动预下载**（`docker-compose.yml` 的 `command` 段，
#    失败不阻塞启动）。要手工预热就落到**宿主的** `./data/huggingface/`。

RUN useradd octoever && chown -R octoever:octoever /app
USER octoever

EXPOSE 8000
CMD ["python", "-m", "octoever.main"]
