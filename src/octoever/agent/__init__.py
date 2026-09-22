"""智能调度（agent）—— 第 4 个业务模块。

把数据问答 / 知识库的能力包成**只读原语工具**，由模型自己决定调哪个、调几次，
最后合成一个答案。定位是**多跳 / 跨源**问题 —— 单跳问题用数据问答更快更便宜。

模块边界（`tests/test_agent_import_boundary.py` 静态钉死）：
只允许 `utils/*`、`api.pipeline`、`api.schemas`、`models.*`、`cost.store`；
**禁止 `crawl.*` 与 `extraction.*`** —— 那两个包里有能不可撤销烧配额的写操作。
"""
