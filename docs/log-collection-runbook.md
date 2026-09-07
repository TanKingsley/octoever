# 日志采集接入 Runbook（B6 可观测性）

> 范围：本文件只管**日志**的收集/接入。指标（Prometheus `/metrics`）与告警（Alertmanager）见
> `deploy/monitoring/README.md`；本仓库不内置日志采集服务，本文说明如何把 `octoever` 产生的
> 结构化日志接进外部 Loki / ELK 等系统。

## 1. 背景与目标

应用在 `LOG_FORMAT=json` 下输出**单行 JSON** 结构化日志，且关键作用域已带 `trace_id`
（一次采集运行 / 一次问数请求 = 一个 trace）。采集端拿到的是现成 JSON 行：

- 逐行 `json.dumps`，无多行散块 → promtail/filebeat 按行解析即可，**不需要 multiline 规则**；
- `trace_id` 字段让「一次运行 / 一次问数」的日志可按一个键聚合，排障从「grep 时间窗」升级为
  「按 trace 拉全链路」；
- 应用侧**零改造**——把 `LOG_FORMAT=json` 打开即可，剩下的都是采集端配置。

## 2. 产出形态

`src/octoever/main.py` 启动时调用 `utils/log_setup.setup_logging(settings.log_format, "{project_root}/data/logs")`：

| 通道 | handler | LOG_FORMAT=json 时 |
|---|---|---|
| console（容器 stdout / `docker logs`） | StreamHandler | 单行 JSON |
| 文件 `data/logs/octoever.log`（按天轮转） | TimedRotatingFileHandler | 单行 JSON（B6：文件与 console 同受 LOG_FORMAT 控制） |

`LOG_FORMAT` 配置项在 `config.py` 中已收紧为 `Literal["text", "json"]`（设错启动即抛，尽早暴露）；
`.env.example:102`：`LOG_FORMAT=text  # text=纯文本 | json=结构化 JSON`。**text 时文件仍是经典文本**，
与采集配置保持一致即可。

### 2.1 每行字段

| 字段 | 说明 |
|---|---|
| `ts` | 本地时间 `%Y-%m-%dT%H:%M:%S`（**无时区后缀**，建议运行容器设 `TZ=UTC` 统一） |
| `lvl` | 日志级别 |
| `logger` | logger 名（多为 `octoever.*`） |
| `msg` | 消息正文 |
| `trace_id` | **仅当处于 trace 作用域**才出现（否则整行无该键） |
| `exc` | **仅异常时出现**（`exc_info` 堆栈文本） |

trace_id 前缀约定：

| 作用域 | trace_id 形如 | 覆盖 |
|---|---|---|
| 智能提取任务 | `task-{task_id}` | extraction/engine 单任务全流程 |
| 问数 / NL2SQL 请求 | `q-{request_id}` | routes_query 单请求（RAG/闲聊/meta/管线全分支） |
| 爬虫运行 | `run-{run_id}` | crawl/runner 单次采集（P1 既有） |

## 3. 轮转与保留

`TimedRotatingFileHandler` 按天轮转（`when="midnight"`）、`backupCount=30`（保留约 30 天）：

```
data/logs/octoever.log            # 当天
data/logs/octoever.log.2026-09-07 # 历史
```

文件被 `.gitignore:15`（`data/logs/`）与 `.dockerignore:35` 忽略；docker compose 挂载 `./data:/app/data`
→ 容器内路径 `/app/data/logs/octoever.log`，宿主机同目录可见。采集器挂同一目录**只读**即可。

## 4. 为什么是 JSON

采集端逐行按 `json` 解析即得结构化字段，无需 grok/正则猜字段边界；`ts/lvl/logger/trace_id`
可整键作为 Loki label 或 ES 字段用于过滤与聚合。

## 5. Loki / promtail 最小接入

在已有监控栈（`deploy/monitoring/`）之外，或用独立 compose：

```yaml
# docker-compose.log.yml（示意）
services:
  loki:
    image: grafana/loki:3.0.0
    command: -config.file=/etc/loki/local-config.yaml
    ports: ["3100:3100"]

  promtail:
    image: grafana/promtail:3.0.0
    command: -config.file=/etc/promtail/config.yml
    volumes:
      - ./data/logs:/var/log/octoever:ro   # 只读挂载同一日志目录
      - ./deploy/promtail.yml:/etc/promtail/config.yml:ro
```

promtail 配置要点（`pipeline_stages` 用 `json` 拆字段、挑少量字段做 label，避免高基数）：

```yaml
scrape_configs:
  - job_name: octoever
    static_configs:
      - targets: [localhost]
        labels:
          job: octoever
          __path__: /var/log/octoever/*.log   # 覆盖轮转产物 *.log.YYYY-MM-DD
    pipeline_stages:
      - json:
          expressions:
            lvl: lvl
            logger: logger
            trace_id: trace_id
      - labels:
          lvl:
          logger:
          trace_id:                            # 想按 trace 聚合则提为 label；量大可只留 msg 搜索
```

Loki 查询示例：`{job="octoever"} |= "trace_id"` 或
`{job="octoever", trace_id="q-3f8a2c1d"}` 拉一次问数全链路。

## 6. ELK / Filebeat 最小接入

Filebeat 的 `json` 解析把顶层字段上提为 ES 字段：

```yaml
filebeat.inputs:
  - type: log
    enabled: true
    paths:
      - /app/data/logs/octoever*.log        # 采集器容器内挂载路径
    json.keys_under_root: true              # JSON 顶层字段直接进根
    json.overwrite_keys: true               # ts/lvl/msg/trace_id 覆盖 filebeat 自带同名键
    json.add_error_key: true                # 解析失败标记 json_error，便于发现非 JSON 行

output.elasticsearch:
  hosts: ["https://es:9200"]
  # index: "octoever-%{+yyyy.MM.dd}"
```

之后在 Kibana 用 `trace_id` 建字段过滤视图即可按一次任务/问数聚合日志。

## 7. 让日志文件出容器（docker compose 部署）

`docker-compose.yml` 主服务段已有（或需确认存在）：

```yaml
services:
  octoever:
    volumes:
      - ./data:/app/data        # log_dir = {project_root}/data/logs → 容器 /app/data/logs
```

- 应用写 `/app/data/logs/octoever.log` → 宿主机 `./data/logs/octoever.log`；
- promtail/filebeat 以同一 `./data/logs`（只读）为目标即可；
- 若不需要文件（只从 stdout 收），保持 `LOG_FORMAT=json`，用 docker logging driver 把
  stdout JSON 送到远端亦可——console handler 本就是 JSON。

## 8. 排障

| 现象 | 原因 / 处理 |
|---|---|
| 采集端解析失败、出现 `json_error` | `LOG_FORMAT` 与采集配置不一致（text 时文件是文本）。确认两端同为 `json`；若已改需重启服务（`setup_logging` 启动期一次性配置）。 |
| `ts` 无时区、跨主机对不上 | 字段是本地时间。运行容器统一 `TZ=UTC`（compose `environment`），或采集端把 `ts` 当字符串、用 `@timestamp`（采集时间）排序。 |
| 日志行没有 `trace_id` | 该行不在 trace 作用域内（如后台巡检、启动日志），或 `LOG_FORMAT=text`。业务请求/任务日志均应有；确需排障可先看 `msg` 内的 `[request_id]` 前缀。 |
| 多副本共写同一文件 | 多实例默认各写同一 `data/logs/octoever.log`，轮转会竞态。多副本建议每副本独立目录或直接走 stdout 采集，不用文件共享。 |
| `trace_id` 提为 label 后高基数 | 只把低频值提 label（`logger/lvl`），`trace_id`/`msg` 留给全文检索或按需再提，控制 Loki/ES 基数。 |

## 9. 相关文件

- 格式化器 / handler：`src/octoever/utils/log_setup.py`（`JSONFormatter` + console/文件两 handler）
- trace 原语：`src/octoever/utils/tracing.py`（`trace_context`/`get_trace_id`）
- 配置：`src/octoever/config.py`（`log_format: Literal["text","json"]`）、`.env.example:102`
- 既有监控（指标/告警，不含日志）：`deploy/monitoring/`
