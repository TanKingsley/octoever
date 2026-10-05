# OctoEver 部署踩坑全记录

> ⚠️ **本文档已过时，仅作历史参考。** 内容基于 v0.11.12（2026-07-08），其中部分信息已不适用：包名已从 `nl2sql` 改为 `octoever`、默认账号不再是 `admin/admin123`、元数据库已从 JSON 文件迁移到 MySQL（需配置 `META_DATABASE_URL`）、ChromaDB 版本已固定。**请以最新部署指南为准：[deploy.md](deploy.md)。**

> 版本：v0.11.12 | 日期：2026-07-08 | 服务器：Ubuntu 22.04, Docker Compose

本文档记录从零开始在腾讯云服务器上部署 OctoEver 遇到的所有问题及解决方案，按时间顺序排列。

---

## 一、构建阶段：Dockerfile 踩坑（5 个问题）

### 1.1 pip install . 安装失败被静默吞掉

**现象**：Docker 镜像构建成功，启动容器报 `ModuleNotFoundError: No module named 'octoever'`。

**根因**：Dockerfile 中以下写法有 shell 陷阱：

```dockerfile
RUN pip install torch && \
    pip install . && \              # ← 如果这里失败（返回非0）
    python -c "..." || echo "skip"   # ← shell 左结合: 整个链失败时 || 执行，返回 0，构建继续
```

`cmd1 && cmd2 && cmd3 || echo` 等价于 `((cmd1 && cmd2) && cmd3) || echo`。如果 `cmd2` 失败 → `cmd3` 跳过 → `|| echo` 执行 → 整体返回成功 → 构建通过但 `pip install .` 根本没装上。

**解决**：拆成独立 RUN，失败要让构建报错：

```dockerfile
RUN pip install torch && pip install .
RUN python -c "..." || echo "skip"   # 模型下载单独一行，允许失败
```

**相关 commit**：`d11a0d4`

---

### 1.2 `--index-url` 覆盖清华源导致依赖下载超时

**现象**：构建到 800 秒 `sympy-6.3MB` 下载超时，速度仅 4.9 kB/s。

**根因**：

```dockerfile
RUN pip install --index-url https://download.pytorch.org/whl/cpu torch && \
    pip install -i https://pypi.tuna.tsinghua.edu.cn/simple .
```

`--index-url` 让 torch 的**所有依赖**（sympy、networkx、fsspec 等）也从 pytorch.org 下载。pytorch.org CDN 在国内极慢（几 kB/s）。

**解决**：清华源为主，pytorch CPU 源为辅：

```dockerfile
RUN pip install \
        -i https://pypi.tuna.tsinghua.edu.cn/simple \
        --extra-index-url https://download.pytorch.org/whl/cpu \
        --trusted-host pypi.tuna.tsinghua.edu.cn \
        --trusted-host download.pytorch.org \
        torch && \
    pip install \
        -i https://pypi.tuna.tsinghua.edu.cn/simple \
        --extra-index-url https://download.pytorch.org/whl/cpu \
        --trusted-host pypi.tuna.tsinghua.edu.cn \
        --trusted-host download.pytorch.org \
        .
```

**相关 commit**：`5fdf739`, `397d42b`

---

### 1.3 `--extra-index-url` 可能拉 CUDA 版 torch

**现象**：用 `--extra-index-url` 时 pip 可能从清华源选 CUDA 版 torch（2.5GB），而不是 CPU 版（192MB）。

**解决**：确认 Dockerfile 最终用 `-i tsinghua --extra-index-url pytorch-cpu` 的组合。因为清华源有 CUDA torch（版本号带 `+cu121`），pytorch CPU 源有 CPU torch（版本号带 `+cpu`），pip 会按版本号解析。实际上清华源镜像的是标准 pypi（torch 不带 CUDA 后缀），`+cpu` 版本只在 pytorch.org/cpu 有，所以 pip 会正确选择。

---

### 1.4 python-multipart 放在 dev 依赖导致运行时缺失

**现象**：容器启动失败，FastAPI 报错 `RuntimeError: Form data requires "python-multipart" to be installed`。

**根因**：`pyproject.toml` 中 `python-multipart` 在 `[project.optional-dependencies] dev` 中。`pip install .` 默认不装 dev 依赖。但代码中有 `UploadFile = File(...)` 端点需要这个包。

**解决**：移到主依赖 `dependencies` 中。

```toml
# 主依赖
"python-multipart>=0.0.9",  # UploadFile 文件上传必需
```

**相关 commit**：`7aedb12`

---

### 1.5 httpx 同样放在 dev 依赖

**现象**：后续排查发现 `httpx` 也在 dev 中，但 `langchain_agent.py` 和 `admin/routes.py` 运行时用到。

**解决**：同样移到主依赖。

```toml
"httpx>=0.27.0",  # LLM 客户端 + admin 调试接口运行时依赖
```

**相关 commit**：`0a12ac5`

---

## 二、启动阶段：docker-compose.yml 踩坑（4 个问题）

### 2.1 ChromaDB：`chroma run` 命令错误

**现象**：ChromaDB 容器无限重启，日志 `error: unrecognized subcommand 'chroma'`。

**根因**：ChromaDB 镜像的 entrypoint 已经是 `chroma`，但 docker-compose.yml 写了：

```yaml
command: chroma run --path /chroma/chroma --host 0.0.0.0 --port 8000
```

实际执行的是 `chroma chroma run ...`。

**解决**：

```yaml
command: run --path /chroma/chroma --host 0.0.0.0 --port 8000
```

**相关 commit**：`1518031`（同一次修了健康检查）

---

### 2.2 ChromaDB 健康检查：curl/wget 都不存在

**现象**：ChromaDB 容器状态一直 `unhealthy`，日志 `exec: "curl": executable file not found in $PATH`。

**尝试过程**：
| 方案 | 结果 |
|------|------|
| `curl` | 镜像没有 curl |
| `wget` | 镜像也没有 wget |
| `bash -c "echo >/dev/tcp/localhost/8000"` | ✅ bash 内置 TCP，不需要外部工具 |

**最终方案**：

```yaml
healthcheck:
  test: ["CMD", "bash", "-c", "echo >/dev/tcp/localhost/8000 || exit 1"]
  interval: 10s
  timeout: 5s
  retries: 5
  start_period: 10s
```

**相关 commit**：`1518031`, `8321b22`

---

### 2.3 docker-compose.yml version 字段废弃警告

**现象**：每次 `docker compose` 命令输出 `WARN: the attribute "version" is obsolete`。

**解决**：删除 `version: "3.8"` 行。

---

### 2.4 ChromaDB 代码只支持本地模式

**现象**：ChromaDB Server 容器在跑，但 OctoEver 仍用 `PersistentClient` 访问本地文件，报 `Permission denied`。

**根因**：`chroma.py` 中只实现了 `PersistentClient`（本地文件模式），docker-compose.yml 设置的 `CHROMA_SERVER_HOST` 环境变量从未被读取。

**解决**：修改 `chroma.py` 支持双模式：

```python
if settings.chroma_server_host:
    _client = chromadb.HttpClient(host=host, port=port, ...)
else:
    _client = chromadb.PersistentClient(path=target_dir, ...)
```

同时在 `config.py` 添加：

```python
chroma_server_host: str = ""     # 为空则用本地 PersistentClient
chroma_server_port: int = 8000
```

**相关 commit**：`179e76e`

---

## 三、运行时踩坑（4 个问题）

### 3.1 MySQL 主机名解析失败

**现象**：日志 `Can't connect to MySQL server on 'mysql-test' ([Errno -3] Temporary failure in name resolution)`。

**根因**：`.env` 中 `DATABASE_URL` 主机名写的是 `mysql-test`，这个域名不存在。

**解决**：如果 MySQL 在宿主机上，用 docker0 网桥 IP 替代 `127.0.0.1`（容器内 `127.0.0.1` 指向容器自己）：

```bash
ip addr show docker0 | grep 'inet '
# 172.17.0.1
```

然后 `.env`：

```
DATABASE_URL=mysql+pymysql://root:密码@172.17.0.1:3306/库名
```

> **为什么不用 `127.0.0.1`？** Docker 容器有独立网络栈，容器内的 `127.0.0.1` 是容器自己，不是宿主机。`docker0` 网桥地址（通常是 `172.17.0.1`）才是容器访问宿主机的地址。

---

### 3.2 HuggingFace 模型下载失败

**现象**：日志 `We couldn't connect to 'https://huggingface.co' to load the files`。

**根因**：Docker 容器无法直接访问 huggingface.co；Dockerfile 中的模型预下载因网络问题失败，被 `|| echo "embedding skip"` 兜底跳过。

**解决**：在宿主机通过国内镜像下载，利用 `./data` 卷挂载共享给容器。

1. 设置环境变量使用国内镜像（docker-compose.yml）：

```yaml
environment:
  - HF_ENDPOINT=https://hf-mirror.com
  - HF_HOME=/app/data/huggingface
```

2. 宿主机下载模型：

```bash
pip3 install sentence-transformers -q
HF_ENDPOINT=https://hf-mirror.com python3 -c "
from sentence_transformers import SentenceTransformer
model = SentenceTransformer('BAAI/bge-small-zh-v1.5', cache_folder='/opt/octoever/data/huggingface')
print('done')
"
```

3. 修正缓存目录层级（sentence-transformers 期望 `hub/` 子目录）：

```bash
mkdir -p /opt/octoever/data/huggingface/hub
mv /opt/octoever/data/huggingface/models--* /opt/octoever/data/huggingface/hub/
```

**相关 commit**：`31b4538`

---

### 3.3 data 目录权限问题

**现象**：日志 `邮件调度异常: [Errno 13] Permission denied: '/app/data/default'`。

**根因**：容器以 `octoever` 用户运行，但宿主机 `./data` 目录由 root 创建，权限为 `755`。

**解决**：

```bash
chmod -R 777 /opt/octoever/data
```

---

### 3.4 git stash 冲突

**现象**：服务器上手动改过 `docker-compose.yml` 后 `git pull` 报冲突。

**解决**：

```bash
git stash                    # 暂存本地改动
git pull origin main         # 拉最新代码
git stash pop                # 恢复本地改动，自动合并
# 如有冲突标记，手动删除 <<<<<< ====== >>>>>> 行即可
sed -i '1,4d' docker-compose.yml  # 删除冲突标记
git add docker-compose.yml
```

---

### 3.5 🔴 功能看不见了 / 接口报 403：**排障第一步先查模块开关**

> 这一节是 2026-09-22 那套「按空间开通模块」能力闸门（见
> [tenant-capability-design.md](tenant-capability-design.md)）上线后的**通用排障第一步**。
> 在怀疑代码、怀疑部署之前，先做这一步 —— 它解释了**大多数**“功能没了”的报告。

**现象**（任一即可）：

- 左侧导航栏某个入口**不见了**；
- 直接敲地址进去，看到的是一张「未开通」的说明页（**不是**白屏、**不是** 404）；
- 某个**接口**返回 403（`detail` 里带模块名）。

**先查这三处，而不是先看日志**：

1. **空间管理**（`/user?tab=spaces`，超级管理员）—— 该空间的模块勾选。
2. **数据库**：`select features from tenants where id = '<租户>'`。
3. **是否刚发布过新模块**（见下方「新模块默认开」）。

#### 🔴 三条最常被搞反的判据

| 判据 | 事实 |
|---|---|
| 「`features` 里**没有** `nl2sql` 这个键 ⇒ 是关的？」 | ❌ **反了。缺键 = 开。** 这是刻意的设计（R7）：升级后新增模块键不能让存量空间**把已有模块丢掉**。所以「没配过」和「配成开」是同一个结果 |
| 「这个空间是超级管理员在用 ⇒ 应该能豁免吧？」 | ❌ **不豁免。** 开通是**按空间**生效的，不因角色而变。超管自己所在空间没开，一样是 403 |
| 「模块关了 ⇒ 所有接口都该 403」 | ❌ **不全是。** 有意放行的有三类：**读**以外的生命周期动作（重试 / 恢复 / 出队）、`GET /tasks/{id}/progress`、以及平台路径（`/api/v1/health`、`/system`、`/docs`）。逐条见设计稿 §6.4 的 D2 例外 |

#### 🔴 新模块默认开（发布时最容易当成 bug 的一条）

`DEFAULT_FEATURES` 由 **`MODULE_TYPES`** 派生 ⇒ **登记一个新模块的那一刻，
所有存量空间就自动开通了它**。

> 🔴 **2026-10-06 收窄**：原本派生自 `RECORD_TYPES`。长期记忆批次给 `RECORD_TYPES`
> 加了 `agent_memory`（**计费口径**）之后，这条"红利"当场变成负债 ——
> 它顺带长出一个**没有任何消费点**的假开关（详见
> [tenant-capability-design.md](tenant-capability-design.md) §4.4 那段引文）。
> ⇒ **登记时要分清是哪一种**：有屏、有用户动作的**业务模块**才进 `MODULE_TYPES`；
> 只是"这笔钱算谁头上"的**辅助性花销**只进 `RECORD_TYPES`。
> ⚠️ 下面这条"存量空间未经同意就获得了"只对**写进 `MODULE_TYPES` 的**成立。

目前体现为：

- **智能调度（agent）**（2026-09-23 上线）—— 一个会调模型、**产生 token 花销**的新入口，
  存量空间**未经同意就获得了**（这是已知且已拍板接受的取舍）。
  取舍的理由与后果写在 [agent-design.md](agent-design.md) §4.1。

⇒ 客户报「账单里多了一项不认识的东西」时，**答案通常不是 bug，而是这一条**。
发布说明里必须点名（写在 [agent-design.md](agent-design.md) §15.1）。
**要关**：空间管理里取消勾选该模块即可，**不用回滚代码**。

#### 🔴 智能调度的**特例**：关掉别的模块，它自己没坏

智能调度是系统里**第一个「模块依赖模块」的模块** —— 它的可用能力按本空间**已开通的模块**
动态装配。所以：

| 现象 | 是不是故障 |
|---|---|
| 关掉「数据问答」⇒ `/agent` 里说「当前空间未开通数据问答，没有可调度的能力」 | ✅ **正常**（页面会明说原因，**不是**每个面板报错） |
| 关掉「数据问答」⇒ `/agent` 仍能对话，但**从不调用任何工具** | ✅ **正常**（退化成普通 LLM 对话） |
| 关掉「智能调度」⇒ 左栏入口消失、`/api/v1/agent/*` 403、直连 `/agent` 见空态页 | ✅ **正常** |
| `/agent` **白屏** | ❌ **故障** —— 多半是 `static/agent-dist/` 的构建产物没入库，或 `middleware/tenant.py` 的 `/agent-dist/` 前缀白名单漏了（js/css 全 401） |

---

## 四、优化：避免反复重建镜像

**问题**：调试期间每次改一行代码都需要 `docker compose build --no-cache`（~10 分钟），极大拖慢效率。

**解决**：源码挂载为 volume + PYTHONPATH，依赖留在镜像里，代码从宿主机实时读取：

```yaml
environment:
  - PYTHONPATH=/app/src
volumes:
  - ./src:/app/src:ro        # 源码挂载（只读）
```

效果：

| 改动类型 | 之前 | 之后 |
|----------|------|------|
| `src/` 代码 | rebuild 10 分钟 | `git pull` + `restart` 2 秒 |
| `pyproject.toml` 依赖 | rebuild 10 分钟 | rebuild 10 分钟（不变） |
| `docker-compose.yml` | `up -d` 5 秒 | `up -d` 5 秒（不变） |

> 只有改依赖或 Dockerfile 时才需要重建镜像。

**相关 commit**：`b05a4a9`

---

## 五、部署步骤速查

### 首次部署

```bash
# 1. 安装 Docker
curl -fsSL https://get.docker.com | bash
sudo usermod -aG docker $USER
exit  # 重新登录

# 2. 克隆代码
cd /opt && git clone https://github.com/TanKingsley/octoever.git
cd octoever

# 3. 配置 .env
cp .env.example .env
nano .env
# 必填：DATABASE_URL, OPENAI_API_KEY, JWT_SECRET

# 4. 构建 + 启动
chmod -R 777 data/
docker compose build octoever
docker compose up -d

# 5. 下载 Embedding 模型（宿主机）
pip3 install sentence-transformers -q
HF_ENDPOINT=https://hf-mirror.com python3 -c "
from sentence_transformers import SentenceTransformer
SentenceTransformer('BAAI/bge-small-zh-v1.5', cache_folder='/opt/octoever/data/huggingface')
"
mkdir -p data/huggingface/hub
mv data/huggingface/models--* data/huggingface/hub/
docker compose restart octoever
```

### 日常更新代码

```bash
cd /opt/octoever
git pull origin main
docker compose restart octoever   # 2 秒
```

### 日常更新依赖

```bash
cd /opt/octoever
git pull origin main
docker compose build octoever      # ~10 分钟，仅 pyproject.toml 变更时需要
docker compose up -d octoever
```

### 查看日志

```bash
docker compose logs -f octoever        # 实时
docker compose logs octoever --tail 50 # 最近 50 行
```

---

## 六、最终 docker-compose.yml

```yaml
services:
  octoever:
    build: .
    image: octoever:latest
    container_name: octoever
    ports:
      - "8000:8000"
    env_file:
      - .env
    environment:
      - CHROMA_SERVER_HOST=chromadb
      - CHROMA_SERVER_PORT=8000
      - PYTHONPATH=/app/src
      - HF_ENDPOINT=https://hf-mirror.com
      - HF_HOME=/app/data/huggingface
    volumes:
      - ./data:/app/data
      - ./src:/app/src:ro
    restart: unless-stopped
    depends_on:
      chromadb:
        condition: service_healthy
    healthcheck:
      test: ["CMD", "curl", "-sf", "--max-time", "5", "http://localhost:8000/api/v1/health"]
      interval: 30s
      timeout: 5s
      retries: 3
      start_period: 45s

  chromadb:
    image: chromadb/chroma:latest
    container_name: octoever-chromadb
    command: run --path /chroma/chroma --host 0.0.0.0 --port 8000
    volumes:
      - ./data/chroma_server:/chroma/chroma
    environment:
      - IS_PERSISTENT=TRUE
      - ANONYMIZED_TELEMETRY=FALSE
    restart: unless-stopped
    healthcheck:
      test: ["CMD", "bash", "-c", "echo >/dev/tcp/localhost/8000 || exit 1"]
      interval: 10s
      timeout: 5s
      retries: 5
      start_period: 10s
```

---

## 七、最终 Dockerfile

```dockerfile
FROM python:3.11-slim-bookworm

WORKDIR /app

RUN sed -i 's/deb.debian.org/mirrors.aliyun.com/g' /etc/apt/sources.list.d/debian.sources && \
    apt-get update && apt-get upgrade -y && \
    apt-get install -y --no-install-recommends curl && \
    rm -rf /var/lib/apt/lists/*

COPY . .

# 清华源为主，pytorch CPU 为辅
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
RUN HF_ENDPOINT=https://hf-mirror.com python -c \
    "from sentence_transformers import SentenceTransformer; SentenceTransformer('BAAI/bge-small-zh-v1.5')" \
    || echo "embedding skip (will download on first run)"

RUN useradd octoever && chown -R octoever:octoever /app
USER octoever

EXPOSE 8000
CMD ["python", "-m", "octoever.main"]
```

---

## 八、Git 工作流：本地 → GitHub → 服务器

### 8.1 完整同步流程

```
本地 Mac                    GitHub                    服务器 Ubuntu
─────────                  ────────                   ─────────────
git add                     git push                  git pull
git commit    ──────────►   origin/main   ──────────►  /opt/octoever
git push                                         docker compose restart
```

每轮调试的标准操作：

```bash
# === 本地 (Mac) ===
git add <files>
git commit -m "fix: 修复xxx"
git push origin main

# === 服务器 (Ubuntu) ===
cd /opt/octoever
git pull origin main
docker compose restart octoever   # 源码挂载后 2 秒重启
```

### 8.2 服务器首次克隆

```bash
cd /opt
git clone https://github.com/TanKingsley/octoever.git
cd octoever
```

> 如果是私有仓库，需要先配置 GitHub SSH Key 或 Personal Access Token。

### 8.3 服务器上 git stash 处理冲突

服务器上 `docker-compose.yml` 曾手动修改过，`git pull` 时冲突：

```bash
# 暂存本地修改 → 拉最新 → 恢复本地修改
git stash
git pull origin main
git stash pop

# 如有冲突标记 <<<<<< ====== >>>>>>，手动删除后再
git add docker-compose.yml
```

### 8.4 部署期间全部提交记录

以下为 2026-07-06 至 2026-07-08 部署相关的全部 commit，按时间倒序：

| 日期 | Commit | 说明 |
|------|--------|------|
| 07-08 | `55f098d` | docs: 部署踩坑全记录——17个问题及解决方案 |
| 07-07 | `31b4538` | feat: 添加 HF_ENDPOINT 国内镜像 + HF_HOME 缓存持久化 |
| 07-07 | `179e76e` | feat: ChromaDB 支持 Server(HttpClient) 模式 |
| 07-07 | `1518031` | fix: ChromaDB 健康检查改用 bash /dev/tcp |
| 07-07 | `8321b22` | fix: ChromaDB 健康检查 curl → wget（镜像不含 curl） |
| 07-07 | `b05a4a9` | feat: 源码挂载为 volume + PYTHONPATH，免重建 |
| 07-07 | `0a12ac5` | fix: httpx 从 dev 移到主依赖 |
| 07-07 | `7aedb12` | fix: python-multipart 从 dev 移到主依赖 |
| 07-07 | `5fdf739` | fix: pip install 清华源为主 + pytorch CPU 为辅 |
| 07-07 | `397d42b` | fix: pip 增加超时/重试/trusted-host 配置 |
| 07-07 | `d11a0d4` | fix: 拆分 RUN 命令，防止 \|\| echo 掩盖失败 |
| 07-07 | `6493da9` | fix: Dockerfile torch 强制 CPU 源 |
| 07-07 | `697dcfa` | perf: CPU版 torch，减少构建内存和体积 |
| 07-07 | `a86c73e` | refactor: Dockerfile 单阶段 + 国内镜像 |
| 07-07 | `9af73b8` | fix: Dockerfile Stage 2 添加 pyproject.toml |
| 07-07 | `3c2ab46` | fix: Dockerfile 添加 PYTHONPATH=/app/src |
| 07-07 | `27a66f2` | fix: Dockerfile 源码未复制导致 octoever 找不到 |
| 07-06 | `f4de5c1` | docs: 13步手把手部署手册 |
| 07-06 | `fb3e1f1` | feat: CORS可配置 + 速率限制 + 部署文档 |
| 07-06 | `1102c84` | feat: v0.11.12 管线拆分 + 会话优化 + 安全加固 |
| 07-06 | `8bcab2c` | chore: 版本号统一为 0.11.11 |
| 07-06 | `81b3ec9` | refactor: v0.11.11 路由拆分 + QueryStore 模块化 |
| 07-06 | `10b6613` | feat: v0.11.11 操作审计 + 运行时日志 + 布局优化 |

### 8.5 涉及的代码文件

部署期间修改的核心文件：

| 文件 | 改动次数 | 主要改动 |
|------|----------|----------|
| `Dockerfile` | ~10 次 | 单阶段、清华源、CPU torch、RUN 拆分、超时重试 |
| `docker-compose.yml` | ~5 次 | ChromaDB 命令/健康检查、源码挂载、HF 镜像 |
| `pyproject.toml` | 2 次 | python-multipart + httpx 移到主依赖 |
| `src/octoever/config.py` | 1 次 | 添加 chroma_server_host/port 配置 |
| `src/octoever/chroma.py` | 1 次 | 支持 HttpClient 远程模式 |
| `.env` | 服务器手动 | DATABASE_URL 主机名、CORS_ORIGINS |
| `.env.example` | 1 次 | CORS_ORIGINS 和 JWT 说明 |
| `docs/deploy.md` | 1 次 | 13步部署手册 |
| `docs/deploy-troubleshoot.md` | 1 次 | 本文档 |
