
# 复盘报告 — 2026-06-26 ~ 2026-06-27

## 问题 1：v0.4.0 / v0.5.0 缺少 Git Tag

**现象**：`git tag` 只输出 v0.2.0、v0.3.0，无法 checkout 到 v0.4.0 或 v0.5.0。

**原因**：v0.4.0 和 v0.5.0 的代码改动在同一个工作区中连续推进，未及时 `git commit` + `git tag`。

**解决**：
- v0.5.0 提交并打 tag：`git tag -a v0.5.0 -m "..."` 
- v0.4.0 因改动与 v0.5.0 混合无法独立切分，变更记录见 `docs/versions/v0.4.0.md`
- 之后每个版本完成后立即 commit + tag

---

## 问题 2：对话消息编辑覆盖失效

**现象**：点击消息 ✏️ 编辑问题后重新查询，原消息未被覆盖，出现重复或错位。

**根因**：
1. `msg-question` 组件未收到自己在 `messages` 数组中的索引，`confirmEdit` 用 `findIndex(m => m.type==='result')` 全局搜索第一个 result，多轮对话时定位到错误的 Q/A 对
2. `doQuery` 的 `replaceMode` 逻辑未校验 `replaceIdx` 是否合法（如指向 error/hist-sql 等非 result 消息），导致降级丢失

**解决**：
- `index.html`: `v-for` 改为 `(m, i)`，传 `:index="i"` 给 `msg-question`
- `app.js` `confirmEdit`: `_replaceIdx` 改为 `this.index + 1`（result 紧跟在 question 后）
- `query-store.js` `doQuery`: 新增 `replaceIdx` 合法性校验，不合法时降级为正常新增

---

## 问题 3：DeepSeek API 频繁重试

**现象**：
```
Retrying request to /chat/completions in 0.467805 seconds
Retrying request to /chat/completions in 0.904045 seconds
```

**根因**：v0.5.0 新增解读+追问后，每次查询产生 3 次 LLM 调用（SQL 生成 + 解读 + 追问），全部使用同一模型 `deepseek-chat`，短时间内并发触发 DeepSeek 限流（429）。

**解决**：
- `LIGHT_MODEL` 从 `deepseek-chat` 改为 `deepseek-v4-flash`（更快更便宜）
- 分工：SQL 生成用 `deepseek-chat`（主模型），解读+追问用 `deepseek-v4-flash`（轻量模型）

---

## 问题 4：系统配置 LLM 测试持续失败

**现象**：系统配置 → 测试 LLM 连接 → 一直报连接失败。

**排查过程**：
1. curl 直接调用 DeepSeek API → ✅ 成功（排除 API Key 和接口问题）
2. Python `openai` SDK 调用 → ❌ SSL 握手超时
3. Python 原生 `ssl.wrap_socket` → ✅ 成功（排除系统 SSL 库问题）
4. `httpx.Client()` 默认参数 → ❌ SSL 失败
5. `httpx.Client(transport=httpx.HTTPTransport(retries=0))` → ✅ 成功
6. `httpx.Client(trust_env=False)` → ✅ 成功

**根因**：macOS 系统代理 `127.0.0.1:29290` 已开启但代理服务已停止。httpx 默认 `trust_env=True` 读取系统代理，所有请求路由到已失效的代理端口导致 SSL 握手超时。curl 不经过系统代理故不受影响。

**解决**：
- `llm/langchain_agent.py:_build_llm`：添加 `http_client=httpx.Client(trust_env=False, timeout=60.0)`
- `admin/routes.py:test_llm_connection`：同上，`trust_env=False, timeout=15.0`
- `max_tokens=10` → `50`，`llm.invoke()` → `await llm.ainvoke()`

**建议**：关闭 macOS 系统代理（系统设置 → 网络 → 高级 → 代理），一劳永逸。

---

## 问题 5：缓存命中后仍消耗大量 Token

**现象**：缓存命中时只跳过 SQL 生成（省 ~1500 tokens），SQL 仍然执行、解读仍然生成。

**分析**：
```
Cache Hit 实际节省：
  Step 3. LLM 生成 SQL → ⏭️ 跳过（省 ~1500 tokens）
  Step 6. DB 执行       → ✅ 照常（数据可能变化，必须执行）
  Step 6.5. 结果解读     → ✅ 照常（数据变了结论也不同）
  Step 7. 推荐追问       → ✅ 照常
```

**结论**：这是正确设计。缓存的是 SQL 模板，不是数据结论。对高频重复问题（"昨天的订单总数"）有效节省 SQL 生成成本，但保证洞察永远基于最新数据。

---

## 经验教训

| 教训 | 改进措施 |
|------|----------|
| 版本号与 Git 同步 | 每个语义化版本完成后立即 `git commit` + `git tag -a` |
| 前端索引传递 | `v-for` 必须带 `(item, index)`，组件需要定位时必须显式传 `:index` |
| LLM 调用成本 | 新增 LLM 调用时评估并发压力，优先使用不同模型分散 |
| httpx 系统代理陷阱 | 服务端应用中 httpx client 统一设置 `trust_env=False` |
| 测试端点健壮性 | 测试端点应使用与生产一致的 http client 配置 |

---

## 问题 6：模板弹窗打开后左侧列表为空，看不到已有模板

**现象**：点击 📝 模板 或 📝 洞察，弹窗左侧模板列表空白，需要点「+ 新建」才能看到编辑区。

**根因**：`watch` 回调里调用了 `async load()` 但没 `await`，模板列表还在加载中就去判断 `tplList.length`，始终为 0，走到 `else newTpl()` 分支。

**解决**：
- 抽取 `_initModal()` 方法，内部 `await this.load()` 确保 API 返回后再判断
- watch 改为 `if(v)this._initModal()`
- save / setDefault / del 方法中 `Q.loadTemplates()` / `Q.loadInsightTemplates()` 加 `await`，确保保存后下拉框同步更新

## 问题 7：模板列表「内置」标记导致 JS 语法错误

**现象**：浏览器报 `Uncaught SyntaxError: Unexpected identifier 'builtin_'`，页面无法加载。

**根因**：Vue 模板字符串为单引号 `'...'` 包裹，内部 `v-if="t.id.startsWith('builtin_')"` 中的 `'builtin_'` 单引号未转义，直接打断了外层 JS 字符串。

**解决**：模板内部改用 `(t.id||'').indexOf('builtin_')===0`，所有字符串统一用 `\'` 转义。Regular JS 代码（methods 内）不受影响，保持 `startsWith('builtin_')`。

## 问题 8：Prompt 模板只有 1 套内置，缺少预设

**现象**：Prompt 模板只有「默认模板」一套，缺少像洞察模板那样的多套预设。

**解决**：在 `prompt/store.py` 新增 3 套内置模板（保守严谨、专家模式、中文友好），与洞察模板对齐为 4 套。Merge 逻辑改为始终合并内置模板，不覆盖用户自定义。内置模板不可删除。
