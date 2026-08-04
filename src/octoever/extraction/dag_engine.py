"""DAG 执行引擎 —— 拓扑排序 + 逐节点执行 + 数据流传递。"""

from __future__ import annotations

import asyncio
import json
import logging
import time as _time
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


@dataclass
class ChainItem:
    """DAG 节点间流转的数据项。"""
    id: str
    source_content: str = ""
    source_ref: str = ""
    results: list[dict] = field(default_factory=list)    # 各节点的提取结果
    metadata: dict = field(default_factory=dict)


class DAGExecutor:
    """任务链 DAG 执行器。

    按照 dag_nodes + dag_edges 定义的拓扑顺序，
    逐节点执行，数据通过 List[ChainItem] 在节点间传递。
    """

    def __init__(self, engine, on_event=None):   # ExtractionEngine 实例 + SSE 事件回调
        self._engine = engine
        self._on_event = on_event or (getattr(engine, '_active_on_event', None))

    # ── 拓扑排序 ──

    def _topological_sort(self, nodes: list[dict], edges: list[dict]) -> list[dict]:
        """Kahn 算法：按依赖顺序排列节点。"""
        node_ids = {n["id"] for n in nodes}
        in_degree: dict[str, int] = {n["id"]: 0 for n in nodes}
        adj: dict[str, list[str]] = {n["id"]: [] for n in nodes}
        for e in (edges or []):
            if e["from"] in node_ids and e["to"] in node_ids:
                adj[e["from"]].append(e["to"])
                in_degree[e["to"]] += 1

        queue = [nid for nid, d in in_degree.items() if d == 0]
        result: list[dict] = []
        node_map = {n["id"]: n for n in nodes}
        while queue:
            nid = queue.pop(0)
            result.append(node_map[nid])
            for to_id in adj.get(nid, []):
                in_degree[to_id] -= 1
                if in_degree[to_id] == 0:
                    queue.append(to_id)

        if len(result) != len(nodes):
            logger.warning(f"[DAG] 可能存在环路: sorted={len(result)} total={len(nodes)}")
        return result

    # ── 主入口 ──

    async def run(self, policy: dict | None, task) -> list[dict]:
        """执行整个 DAG，返回最终结果列表。"""
        if not policy:
            logger.warning("[DAG] 策略为空，跳过执行")
            return []

        nodes = policy.get("config", {}).get("dag_nodes", []) if isinstance(policy, dict) else []
        edges = policy.get("config", {}).get("dag_edges", []) if isinstance(policy, dict) else []
        if not nodes:
            logger.warning("[DAG] 无 DAG 节点，跳过执行")
            return []

        sorted_nodes = self._topological_sort(nodes, edges)
        chain_desc = ' → '.join(n['type']+'('+n['id'][:6]+')' for n in sorted_nodes)
        logger.info(f"[DAG] 拓扑排序: {chain_desc}")
        self._engine._emit_log("INFO", f"[DAG] 任务链: {chain_desc}")

        node_outputs: dict[str, list[ChainItem]] = {}
        final_results: list[dict] = []

        for idx, node in enumerate(sorted_nodes):
            label = node.get('type', '?') + '(' + node.get('id', '')[:6] + ')'
            ntype = node.get('type','')
            self._engine._emit_log("INFO", f"[DAG-{idx+1}/{len(sorted_nodes)}] 执行节点: {label}")
            if self._on_event:
                self._engine._emit(self._on_event, "dag_node", {"idx":idx,"total":len(sorted_nodes),"id":node.get("id",""),"type":ntype,"label":ntype,"status":"running","items":0,"elapsed_ms":0})
            t0 = _time.perf_counter()
            try:
                items = await self._execute_node(node, nodes, edges, node_outputs, task)
                elapsed = round((_time.perf_counter() - t0) * 1000, 1)
                node_outputs[node["id"]] = items
                self._engine._emit_log("SUCCESS", f"[DAG-{idx+1}/{len(sorted_nodes)}] {label} 完成: {len(items)} 条, {elapsed}ms")
                if self._on_event:
                    self._engine._emit(self._on_event, "dag_node", {"idx":idx,"total":len(sorted_nodes),"id":node.get("id",""),"type":ntype,"label":ntype,"status":"done","items":len(items),"elapsed_ms":elapsed})
                if node["type"] == "end":
                    final_results = items
            except Exception as e:
                elapsed = round((_time.perf_counter() - t0) * 1000, 1)
                logger.error(f"[DAG] 节点执行失败: {label} error={e}")
                self._engine._emit_log("ERROR", f"[DAG-{idx+1}/{len(sorted_nodes)}] {label} 失败({elapsed}ms): {e}")
                if self._on_event:
                    self._engine._emit(self._on_event, "dag_node", {"idx":idx,"total":len(sorted_nodes),"id":node.get("id",""),"type":ntype,"label":ntype,"status":"failed","items":0,"elapsed_ms":elapsed})

        self._engine._emit_log("SUCCESS", f"[DAG] 执行完成: {len(final_results)} 条结果")
        return final_results

    # ── 节点执行分发 ──

    async def _execute_node(self, node: dict, nodes: list[dict], edges: list[dict],
                            outputs: dict[str, list[ChainItem]], task) -> list[ChainItem]:
        ntype = node.get("type", "")
        if ntype == "start":
            return await self._exec_start(node, task)
        elif ntype in ("task", "retry"):
            return await self._exec_task(node, outputs, edges, task)
        elif ntype == "condition":
            return await self._exec_condition(node, outputs, edges)
        elif ntype == "vote":
            return await self._exec_vote(node, outputs, edges)
        elif ntype == "merge":
            return await self._exec_merge(node, outputs, edges)
        elif ntype == "end":
            return await self._exec_end(node, outputs, edges, task)
        return []

    # ── 上游数据收集 ──

    def _get_upstream_items(self, node_id: str, edges: list[dict],
                            outputs: dict[str, list[ChainItem]]) -> list[ChainItem]:
        """收集上游节点的输出，按边端口（port）筛选 condition 分支数据。"""
        incoming = [e for e in (edges or []) if e.get("to") == node_id]
        if not incoming:
            return []
        all_items: list[ChainItem] = []
        seen = set()
        for e in incoming:
            upstream_id = e.get("from", "")
            port = e.get("port", "")
            for item in outputs.get(upstream_id, []):
                if item.id in seen:
                    continue
                # condition 分支筛选：只收集匹配 port 的数据
                if port in ("true", "false"):
                    if item.metadata.get("_branch") != port:
                        continue
                seen.add(item.id)
                all_items.append(item)
        return all_items

    # ── Start：读取数据源 ──

    async def _exec_start(self, node: dict, task) -> list[ChainItem]:
        engine = self._engine
        items_raw = await engine._read_source(task)
        chain_items = []
        for r in items_raw:
            cid = r.get("ref", f"item_{len(chain_items)}")
            chain_items.append(ChainItem(
                id=cid,
                source_content=r.get("content", ""),
                source_ref=r.get("ref", ""),
                metadata={"_cloud_file": r.get("_cloud_file", False),
                          "_file_path": r.get("_file_path", ""),
                          "_filename": r.get("_filename", "")},
            ))
        engine._emit_log("INFO", f"[DAG-Start] 读取 {len(chain_items)} 条数据")
        return chain_items

    # ── Task / Retry：调用 LLM 提取 ──

    async def _exec_task(self, node: dict, outputs: dict[str, list[ChainItem]],
                         edges: list[dict], task) -> list[ChainItem]:
        items = self._get_upstream_items(node["id"], edges, outputs)
        if not items:
            return []

        config_id = node.get("config_id", "") or task.config_id
        model_id = node.get("model_id", "") or task.model_id
        config = self._engine._store.get_config(config_id) if config_id else None
        model = self._engine._store.get_model(model_id) if model_id else None

        engine = self._engine
        retry = node.get("type") == "retry"

        results_list: list[ChainItem] = []
        for item in items:
            if retry:
                # 重试模式：只处理上游失败的项
                last_result = item.results[-1] if item.results else {}
                if last_result.get("status") == "success":
                    results_list.append(item)
                    continue

            content = item.source_content
            source_ref = item.source_ref
            engine._emit_log("INFO", f"[DAG-Task] 提取: {source_ref} len={len(content)}")

            result = await engine._extract_one(
                content, source_ref, 0, config, model,
                _cloud_file=item.metadata.get("_cloud_file", False),
                _file_path=item.metadata.get("_file_path", ""),
                _filename=item.metadata.get("_filename", ""),
                _task=task,
            )
            item.results.append(result)
            results_list.append(item)

        ok = sum(1 for i in results_list if i.results and i.results[-1].get('status') in ('success','pending_review'))
        engine._emit_log("INFO" if ok else "WARN", f"[DAG-Task] 完成: {len(results_list)} 条, success={ok}")
        return results_list

    # ── Condition：按规则分流 ──

    async def _exec_condition(self, node: dict, outputs: dict[str, list[ChainItem]],
                              edges: list[dict]) -> list[ChainItem]:
        items = self._get_upstream_items(node["id"], edges, outputs)
        if not items:
            return items

        field = node.get("cond_field", "confidence")
        op = node.get("cond_op", "<")
        cond_value = node.get("cond_value", "80")

        logger.info(f"[DAG-Condition] {field} {op} {cond_value}, 共 {len(items)} 条")

        true_items = []
        false_items = []
        for item in items:
            match = False
            last = item.results[-1] if item.results else None
            if field == "confidence":
                conf = last.get("confidence", {}) if last else {}
                val = sum(conf.values()) / len(conf) * 100 if conf else 0
                try:
                    threshold = float(cond_value)
                except ValueError:
                    threshold = 80
                if op == "<":  match = val < threshold
                elif op == ">=": match = val >= threshold
                elif op == "<=": match = val <= threshold
                elif op == ">":  match = val > threshold
                elif op == "==": match = abs(val - threshold) < 0.01
            elif field == "extracted_field":
                field_name = node.get("cond_field_name", "")
                extracted = last.get("extracted", {}) if last else {}
                actual = str(extracted.get(field_name, ""))
                if op == "==": match = actual == str(cond_value)
                elif op == "!=": match = actual != str(cond_value)
                elif op == "contains": match = str(cond_value) in actual
            if match:
                true_items.append(item)
            else:
                false_items.append(item)

        logger.info(f"[DAG-Condition] 分流: True={len(true_items)} False={len(false_items)}")

        # 给每个 item 打上路由标记，供下游节点按 port 取用
        for item in true_items:
            item.metadata["_branch"] = "true"
        for item in false_items:
            item.metadata["_branch"] = "false"
        return true_items + false_items

    # ── Vote：多结果择优 ──

    async def _exec_vote(self, node: dict, outputs: dict[str, list[ChainItem]],
                         edges: list[dict]) -> list[ChainItem]:
        items = self._get_upstream_items(node["id"], edges, outputs)
        if not items:
            return items

        strategy = node.get("vote_strategy", "highest_confidence")
        logger.info(f"[DAG-Vote] 策略={strategy}, 共 {len(items)} 条")

        for item in items:
            if len(item.results) >= 2:
                # 取置信度最高的结果
                best = max(item.results, key=lambda r: sum(
                    r.get("confidence", {}).values()) / max(len(r.get("confidence", {})), 1))
                item.results = [best]

        return items

    # ── Merge：多分支合并 ──

    async def _exec_merge(self, node: dict, outputs: dict[str, list[ChainItem]],
                          edges: list[dict]) -> list[ChainItem]:
        items = self._get_upstream_items(node["id"], edges, outputs)
        strategy = node.get("merge_strategy", "union")
        logger.info(f"[DAG-Merge] 策略={strategy}, 共 {len(items)} 条")

        # Union: 按 id 去重
        seen = set()
        merged = []
        for item in items:
            if item.id not in seen:
                seen.add(item.id)
                merged.append(item)
            else:
                # 同 id 的多分支结果：合并 results
                existing = next(i for i in merged if i.id == item.id)
                existing.results.extend(item.results)

        return merged

    # ── End：落库 ──

    async def _exec_end(self, node: dict, outputs: dict[str, list[ChainItem]],
                        edges: list[dict], task) -> list[ChainItem]:
        items = self._get_upstream_items(node["id"], edges, outputs)
        logger.info(f"[DAG-End] 落库 {len(items)} 条")

        success_count = sum(1 for i in items
                           if i.results and i.results[-1].get("status") in ("success", "pending_review"))
        task.success_count = success_count
        task.failed_count = len(items) - success_count
        task.total_count = len(items)
        task.pending_count = 0
        task.progress_pct = 100
        self._engine._store.update_task(task.id, {
            "success_count": success_count, "failed_count": task.failed_count,
            "total_count": task.total_count, "pending_count": 0, "progress_pct": 100,
        })

        # 写入结果存储（始终执行，前端展示用）
        try:
            all_results = []
            for item in items:
                for r in item.results:
                    r["task_id"] = task.id
                    all_results.append(r)
            self._engine._store.save_results(task_id=task.id, results=all_results)
            self._engine._emit_log("SUCCESS", f"[DAG-End] 结果写入: {len(all_results)} 条")
        except Exception as e:
            logger.error(f"[DAG-End] 结果写入失败: {e}")

        # 数据库落库（可选）
        if task.exec_settings.get("save_to_db"):
            try:
                await self._engine._save_results_to_db(task)
                self._engine._emit_log("SUCCESS", "[DAG-End] 数据库落库完成")
            except Exception as e:
                logger.error(f"[DAG-End] 落库失败: {e}")

        return items
