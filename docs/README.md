# 文档索引

> 2026-10-24 整理。**顶层只留 15 份**，其余设计稿原文全部搬进 [`archive/`](archive/)。
> 想知道"现在是什么样"，看顶层这几份；想知道"当初为什么这么定"，去 `archive/` 找同名文件。

## 顶层：这 15 份

| 文件 | 什么时候看 | 状态 |
|---|---|---|
| [onboarding.md](onboarding.md) | **第一次进项目**，先看这份 | ✅ 权威现状 |
| [architecture.md](architecture.md) | 想知道后端怎么分层、数据怎么流 | ✅ 活跃 |
| [product.md](product.md) | 模块地图、能力开关、数据治理（分级 / 标注 / RLS / 成本防护）、API Key、通知、NL2SQL 质量 | ✅ 14 份设计稿压缩 |
| [case-linking-business-logic.md](case-linking-business-logic.md) | **串并案当前完整业务逻辑**：E6 身份簇 + S 线特征相似、硬门 / 权重 / v6 动作指纹 / 场景包 / 人工处置 / 已知缺口 | ✅ 权威现状（2026-11-30） |
| [case-type-governance-design.md](case-type-governance-design.md) | **B0 类型治理 / B1 语义类型组**：治理表 + 扫描/提议/人工审批/覆盖率/版本；B1 仅无 hint 兜底 | ✅ B0-1 + B0-2 最小界面 + B1-1 + 批 A（专项测试绿）；批量/CSV 待做 |
| [agent.md](agent.md) | 智能调度（Agent）全模块：运行时、工具与能力包、观测与成本、记忆、界面、**已否决方案**、红线 | ✅ 40 份设计稿压缩 |
| [crawl.md](crawl.md) | 爬虫全模块：采集链路、模板、存续任务、风控、屏幕、上生产清单、待办、红线 | ✅ 12 份设计稿压缩 |
| [deploy.md](deploy.md) | 从零部署 | ✅ **详细，故意不精简** |
| [server-upgrade-runbook.md](server-upgrade-runbook.md) | 升级已有部署（含 `.env` 缺键检查） | ✅ **详细** |
| [zero-downtime-deploy.md](zero-downtime-deploy.md) | 零停机发布 | ✅ **详细** |
| [backup-recovery.md](backup-recovery.md) | 备份与恢复 | ✅ **详细** |
| [api.md](api.md) | 接口参考 | 🟡 部分过期 |
| [pending-worklist.md](pending-worklist.md) | **唯一待办账本** —— 判断"还要干什么"只认这份 | ✅ 活跃 |
| [postmortems.md](postmortems.md) | 复盘与线上事故（2025-06 ~ 2026-08） | 📦 归档 |
| [legacy-notes.md](legacy-notes.md) | ⚠️ 已过时 / 已被取代的旧文档，仅供考古 | 📦 归档 |
| [README.md](README.md) | 本页 | — |

目录：[`archive/`](archive/) 设计稿原文 · [`versions/`](versions/) 版本演进史 · [`data-side/`](data-side/) 数据侧对外方案 · [`prototype/`](prototype/) 原型

## archive/ 里有什么

68 份设计稿 / PRD / 方案原文，按原文件名存放，**一个字没删**。代码注释、待办账本、记忆里引用的路径都已同步指到这里。

三种情况才需要进去：

1. 代码里看到 `docs/archive/xxx-design.md §N` 这种注释 —— 那是当时的详细推导。
2. 顶层压缩稿写「详见原文」或「两稿冲突，见原文」—— 去核对。
3. 想知道某个功能**为什么否决了**（`archive/agent-runtime-hooks-design.md`、`archive/agent-tool-pruning-design.md` 这类）。

⛔ 别把 `archive/` 当现状：里面的"现状"是写作当天的情况。

## versions/

`01`~`20` 是按阶段叙述的演进史（查"某功能为什么长这样"最好用）；`versions/archive/` 是六份区间存档，逐版本原始记录合并在里面。

## 写新文档的规矩

1. **一个主题一份**。同一主题的后续设计**改原文件**（顶部记「YYYY-MM-DD 改判」），⛔ 不开 `-v2`。
2. 结论变了就**改顶层压缩稿**，然后把详细推导丢进 `archive/`。
3. 失效了就**标横幅**（"⚠️ 已被 x 取代"），或者并进 [legacy-notes.md](legacy-notes.md)。
4. 复盘 / 事故**追加到** [postmortems.md](postmortems.md) 顶部，⛔ 不新建文件。
5. 部署四份（deploy / 升级 / 零停机 / 备份）**保持详细**，不要压缩。

## 2026-10-24 合并账

**第一轮**（顶层 91 → 79）：`log-collection-runbook` `sso-config` → deploy；`crawl-extraction-handoff-prd` → handoff-plan；`agent-cockpit-phase1-smoke` → cockpit-plan；`crawler-optimization` `crawler-production-gaps` → capability-report；3 份复盘 → [postmortems.md](postmortems.md)；6 份过期文档 → [legacy-notes.md](legacy-notes.md)；`versions/archive/` 113 份 → 6 份区间存档。

**第二轮**（79 → 14）：40 份 Agent 设计稿 + 12 份爬虫文档 + 14 份产品文档分别压成 [agent.md](agent.md) / [crawl.md](crawl.md) / [product.md](product.md)，原文全部移入 [`archive/`](archive/)。

> 原文一个字没丢；删除/移动的文件都能从 git 历史取回。
