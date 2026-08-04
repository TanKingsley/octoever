"""DAG AI 分析端点。"""

from __future__ import annotations

import asyncio
import logging
import time as _time

from fastapi import APIRouter, Request

from ..config import settings

logger = logging.getLogger(__name__)

router = APIRouter(tags=["extraction"])

_NODE_LABELS = {
    "start": "数据起始（唯一入口，读取数据源）",
    "task": "LLM提取（调用模型做结构化提取）",
    "retry": "失败重试（仅重跑上游失败的项）",
    "condition": "条件分流（按置信度/状态路由True/False分支）",
    "vote": "模型投票（多路并行结果择优）",
    "merge": "分支合并（多分支数据汇聚去重）",
    "end": "数据落库（最终结果持久化）",
}


@router.post("/dag/summarize")
async def dag_summarize(request: Request):
    """AI 分析 DAG 链路，生成自然语言描述。"""
    body = await request.json()
    nodes = body.get("nodes", [])
    edges = body.get("edges", [])
    if not nodes:
        return {"status": "failed", "error": "无节点数据"}

    node_lines = []
    for n in nodes:
        t = n.get("type", "?")
        label = _NODE_LABELS.get(t, t)
        extras = []
        if t in ("task", "retry"):
            if n.get("config_id"):
                extras.append(f"提取配置={n['config_id'][:12]}")
            else:
                extras.append("使用任务默认配置")
            if n.get("model_id"):
                extras.append(f"指定模型={n['model_id'][:12]}")
        if t == "condition":
            extras.append(f"字段={n.get('cond_field','confidence')} {n.get('cond_op','<')} {n.get('cond_value','80')}")
        if t == "vote":
            extras.append(f"策略={n.get('vote_strategy','highest_confidence')}")
        if t == "merge":
            extras.append(f"策略={n.get('merge_strategy','union')}")
        extra = " · ".join(extras) if extras else ""
        node_lines.append(f"- {t}: {label} {('['+extra+']') if extra else ''}")

    edge_lines = []
    for e in (edges or []):
        port = e.get("port", "")
        label = ""
        if port == "true":
            label = " (True分支)"
        elif port == "false":
            label = " (False分支)"
        edge_lines.append(f"  {e.get('from','')[:8]} → {e.get('to','')[:8]}{label}")

    prompt = f"""你是 DAG 流水线分析专家。以下是七种节点定义：
- 数据起始(start)：唯一入口，读取任务数据源
- LLM提取(task)：调用模型提取结构化字段
- 失败重试(retry)：仅重跑上游失败项
- 条件分流(condition)：按规则分流 True/False 两路
- 模型投票(vote)：多路并行结果择优
- 分支合并(merge)：多分支汇聚去重
- 数据落库(end)：结果持久化

用户 DAG（{len(nodes)}节点 {len(edges)}连线）：
{chr(10).join(node_lines)}

连线：
{chr(10).join(edge_lines) if edge_lines else '  无连线'}

请分析并输出（简洁，禁止客套话，直接说事）：

1. 流程概述：一句话说清链路从哪开始、经哪些节点、到哪结束
2. 关键配置：有自定义配置的节点标注出来，说明自定义了什么
3. 问题诊断（无问题则跳过）：
   - 未连接端口的节点
   - Condition 未同时连 True/False
   - 无 End 节点
   - 孤立节点
   - 任务节点未指定提取配置
4. 优化建议（无则跳过）：如冗余步骤、可合并节点、建议加 vote/merge 等

直接输出，禁止「好的」、「以下是分析」等开头语："""

    try:
        from ..llm.langchain_agent import _build_llm
        from langchain_core.messages import HumanMessage

        logger.info(f"DAG总结请求: nodes={len(nodes)} edges={len(edges)} prompt_len={len(prompt)} model={settings.light_model}")
        llm = _build_llm(model=settings.light_model, temperature=0.3, cost_label="dag-summary")
        t0 = _time.perf_counter()
        response = await asyncio.wait_for(llm.ainvoke([HumanMessage(content=prompt)]), timeout=90)
        elapsed = round((_time.perf_counter() - t0) * 1000, 1)
        content = response.content if hasattr(response, "content") else str(response)
        logger.info(f"DAG总结成功: {elapsed}ms preview={content[:80]}")
        return {"status": "success", "summary": content.strip(), "duration_ms": elapsed}
    except Exception as e:
        logger.warning(f"DAG总结失败: {type(e).__name__}: {e}", exc_info=True)
        return {"status": "failed", "error": f"{type(e).__name__}: {str(e)[:300]}"}
