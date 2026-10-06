"""智能调度（agent）—— 第 4 个业务模块。

把数据问答 / 知识库的能力包成**只读原语工具**，由模型自己决定调哪个、调几次，
最后合成一个答案。定位是**多跳 / 跨源**问题 —— 单跳问题用数据问答更快更便宜。

模块边界（`tests/test_agent_tools.py::test_no_write_capable_imports` 用 AST 静态钉死）：
放行 `utils/*`、`models.*`、`cost`、`config`、`llm`、`db`、`metrics_business`，
`api` 侧只放行 `pipeline` / `schemas` / `deps`（放行整个 `api` 会形成循环 import）；
**禁止 `crawl.*` 与 `extraction.*`** —— 那两个包里有能不可撤销烧配额的写操作。

⚠️ **放行名单的真身在上面那条用例里**（`_ALLOWED_OCTOEVER` / `_ALLOWED_API`）：
⛔ 别在这里再抄一份 —— 抄的这一份**不会跟着改**，而它读起来像是权威。
（此前这里指着一个**已经不存在的** `tests/test_agent_import_boundary.py`，那条指针
让人以为边界没人管；实际上管它的用例一直在跑。）
"""
