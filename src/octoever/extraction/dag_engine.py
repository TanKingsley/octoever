"""DAG 执行引擎 —— 拓扑排序 + 逐节点执行 + 数据流传递。"""

from __future__ import annotations

import asyncio
import json
import logging
import time as _time
from dataclasses import dataclass, field

from ..config import settings
from .store import get_extraction_store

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

    def __init__(self, engine, store=None):  # store=ChainStore 时写链存储，否则写提取存储
        self._engine = engine
        self._store = store  # ChainStore or None (None → fallback to ExtractionStore)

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
            self._engine._emit_log("INFO", f"[DAG-{idx+1}/{len(sorted_nodes)}] 执行节点: {label}")
            t0 = _time.perf_counter()
            try:
                items = await self._execute_node(node, nodes, edges, node_outputs, task)
                elapsed = round((_time.perf_counter() - t0) * 1000, 1)
                node_outputs[node["id"]] = items
                self._engine._emit_log("SUCCESS", f"[DAG-{idx+1}/{len(sorted_nodes)}] {label} 完成: {len(items)} 条, {elapsed}ms")
                if node["type"] == "end":
                    final_results = items
            except Exception as e:
                elapsed = round((_time.perf_counter() - t0) * 1000, 1)
                logger.error(f"[DAG] 节点执行失败: {label} error={e}")
                self._engine._emit_log("ERROR", f"[DAG-{idx+1}/{len(sorted_nodes)}] {label} 失败({elapsed}ms): {e}")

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
        elif ntype == "split":
            return await self._exec_split(node, outputs, edges)
        elif ntype == "http":
            return await self._exec_http(node, outputs, edges)
        elif ntype == "transform":
            return await self._exec_transform(node, outputs, edges)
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
        fallback_model_id = node.get("fallback_model_id", "")
        fallback_model = self._engine._store.get_model(fallback_model_id) if fallback_model_id else None
        dag_max_retries = int(node.get("max_retries", 0) or 0)
        dag_retry_interval = int(node.get("retry_interval", 5) or 5)

        engine = self._engine
        results_list: list[ChainItem] = []
        total = len(items)
        processed = 0
        sum_elapsed = 0.0
        for item in items:
            content = item.source_content
            source_ref = item.source_ref

            # 主模型提取，内部重试由 _extract_one 处理
            result = await engine._extract_one(
                content, source_ref, 0, config, model,
                max_retries=dag_max_retries, retry_interval=dag_retry_interval,
                _cloud_file=item.metadata.get("_cloud_file", False),
                _file_path=item.metadata.get("_file_path", ""),
                _filename=item.metadata.get("_filename", ""),
                _task=task,
            )

            # 降级模型：主模型全部重试失败后换备用模型再试一次
            if result.get("status") not in ("success", "pending_review") and fallback_model:
                engine._emit_log("INFO", f"[DAG-Task] 降级模型: {source_ref} → {fallback_model.name}")
                result = await engine._extract_one(
                    content, source_ref, 0, config, fallback_model,
                    max_retries=0,
                    _cloud_file=item.metadata.get("_cloud_file", False),
                    _file_path=item.metadata.get("_file_path", ""),
                    _filename=item.metadata.get("_filename", ""),
                    _task=task,
                )

            item.results.append(result)
            results_list.append(item)
            processed += 1
            # 实时更新处理进度（非最终结果判定）
            task.processed_count = getattr(task, 'processed_count', 0) + 1
            task.pending_count = task.total_count - processed
            task.progress_pct = round(processed / total * 100, 1)
            if result.get("duration_ms"):
                sum_elapsed += result["duration_ms"]
                task.avg_duration_ms = round(sum_elapsed / processed, 1)
            store = self._store or self._engine._active_store
            store.update_task(task.id, {
                "pending_count": task.pending_count,
                "progress_pct": task.progress_pct,
                "avg_duration_ms": task.avg_duration_ms,
            })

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
            if len(item.results) < 2:
                continue
            if strategy == "highest_confidence":
                best = max(item.results, key=lambda r: sum(
                    r.get("confidence", {}).values()) / max(len(r.get("confidence", {})), 1))
                item.results = [best]
            elif strategy == "majority":
                # 多数一致：结果完全相同则保留，否则取第一个
                texts = [json.dumps(r.get("extracted", {}), sort_keys=True, ensure_ascii=False) for r in item.results]
                from collections import Counter
                most = Counter(texts).most_common(1)[0]
                best = item.results[texts.index(most[0])]
                item.results = [best]
            elif strategy == "weighted":
                # 加权投票：按置信度加权
                best = max(item.results, key=lambda r: sum(
                    r.get("confidence", {}).values()) / max(len(r.get("confidence", {})), 1))
                item.results = [best]
            elif strategy == "unanimous":
                # 全票通过：所有结果一致才保留，否则标记失败
                texts = [json.dumps(r.get("extracted", {}), sort_keys=True, ensure_ascii=False) for r in item.results]
                if len(set(texts)) == 1:
                    item.results = [item.results[0]]
                else:
                    item.results = [{"status": "failed", "error": "投票未达成一致", "source_ref": item.source_ref}]

        return items

    # ── Merge：多分支合并 ──

    async def _exec_merge(self, node: dict, outputs: dict[str, list[ChainItem]],
                          edges: list[dict]) -> list[ChainItem]:
        items = self._get_upstream_items(node["id"], edges, outputs)
        strategy = node.get("merge_strategy", "union")
        logger.info(f"[DAG-Merge] 策略={strategy}, 共 {len(items)} 条")

        if strategy == "union":
            seen = set()
            merged = []
            for item in items:
                if item.id not in seen:
                    seen.add(item.id)
                    merged.append(item)
                else:
                    existing = next(i for i in merged if i.id == item.id)
                    existing.results.extend(item.results)
            return merged
        elif strategy == "priority":
            # 优先级覆盖：同 ID 后面的覆盖前面
            seen = {}
            for item in items:
                seen[item.id] = item
            return list(seen.values())
        elif strategy == "first":
            # 取首个非空
            seen = set()
            merged = []
            for item in items:
                if item.id not in seen:
                    seen.add(item.id)
                    merged.append(item)
            return merged
        elif strategy == "concat":
            # 数组拼接：同 ID 结果追加
            seen = {}
            for item in items:
                if item.id in seen:
                    seen[item.id].results.extend(item.results)
                else:
                    seen[item.id] = item
            return list(seen.values())

        return items

    # ── Split：数据分流 ──

    async def _exec_split(self, node: dict, outputs: dict[str, list[ChainItem]],
                           edges: list[dict]) -> list[ChainItem]:
        items = self._get_upstream_items(node["id"], edges, outputs)
        logger.info(f"[DAG-Split] 分流 {len(items)} 条 → 复制到所有下游")
        return items  # 直接透传，多下游各取一份

    # ── HTTP：外部 API 调用 ──

    async def _exec_http(self, node: dict, outputs: dict[str, list[ChainItem]],
                          edges: list[dict]) -> list[ChainItem]:
        items = self._get_upstream_items(node["id"], edges, outputs)
        url = node.get("http_url", "")
        method = node.get("http_method", "POST")
        headers_str = node.get("http_headers", "{}")
        body_tpl = node.get("http_body", "")
        if not url:
            logger.warning("[DAG-HTTP] 未配置 URL，跳过")
            return items
        try:
            headers = json.loads(headers_str) if headers_str else {}
        except Exception:
            headers = {}
        logger.info(f"[DAG-HTTP] {method} {url}, 共 {len(items)} 条")
        import aiohttp
        for item in items:
            try:
                # 模板替换
                body = body_tpl
                if body and item.results:
                    latest = item.results[-1].get("extracted", {})
                    for k, v in latest.items():
                        body = body.replace("{{"+k+"}}", str(v))
                async with aiohttp.ClientSession() as session:
                    async with session.request(method, url, headers=headers, data=body, timeout=aiohttp.ClientTimeout(total=30)) as resp:
                        resp_text = await resp.text()
                        item.results.append({
                            "status": "success" if resp.status < 400 else "failed",
                            "extracted": {"_http_response": resp_text[:2000]},
                            "error": resp_text[:200] if resp.status >= 400 else "",
                            "source_ref": item.source_ref,
                        })
            except Exception as e:
                item.results.append({"status": "failed", "error": f"HTTP请求失败: {e}", "source_ref": item.source_ref})
        return items

    # ── Transform：模板转换 ──

    async def _exec_transform(self, node: dict, outputs: dict[str, list[ChainItem]],
                               edges: list[dict]) -> list[ChainItem]:
        items = self._get_upstream_items(node["id"], edges, outputs)
        template_str = node.get("transform_template", "")
        if not template_str:
            return items
        try:
            tpl = json.loads(template_str)
        except Exception:
            logger.warning(f"[DAG-Transform] 模板解析失败")
            return items
        logger.info(f"[DAG-Transform] 模板转换 {len(items)} 条, 映射 {len(tpl)} 个字段")
        for item in items:
            if not item.results:
                continue
            latest = item.results[-1].get("extracted", {})
            transformed = {}
            for target_key, expr in tpl.items():
                val = expr
                # 简单替换: {{field}} → latest[field]
                for k, v in latest.items():
                    val = val.replace("{{"+k+"}}", str(v) if v else "")
                transformed[target_key] = val
            item.results.append({
                "status": "success",
                "extracted": transformed,
                "source_ref": item.source_ref,
            })
        return items

    # ── End 输出：文件导出 / HTTP 回调 ──

    def _cell_safe(self, v):
        """导出单元格安全化：dict/list 转 JSON 字符串，None 转空串。"""
        if v is None:
            return ""
        if isinstance(v, (dict, list)):
            return json.dumps(v, ensure_ascii=False)
        return v

    async def _export_file(self, task, all_results: list[dict], node: dict) -> str:
        """DAG 端节点文件导出：按 filename_template 写盘 data/{tenant}/exports/。"""
        import csv as _csv
        import os
        from datetime import datetime as _dt
        from pathlib import Path

        fmt = (node.get("export_format") or "csv").lower()
        tmpl = node.get("filename_template") or "result_{{task_id}}"
        fname = (tmpl.replace("{{date}}", _dt.now().strftime("%Y-%m-%d"))
                     .replace("{{task_id}}", task.id))
        fname = os.path.basename(fname) or f"result_{task.id}"  # 防路径穿越
        tenant_dir = Path(settings.project_root) / "data" / self._engine._tenant_id / "exports"
        tenant_dir.mkdir(parents=True, exist_ok=True)
        path = tenant_dir / f"{task.id}_{fname}.{fmt}"

        extracted_keys: list[str] = []
        for r in all_results:
            for k in (r.get("extracted") or {}).keys():
                if k not in extracted_keys:
                    extracted_keys.append(k)

        if fmt == "json":
            path.write_text(
                json.dumps({"task_id": task.id, "count": len(all_results), "results": all_results},
                           ensure_ascii=False),
                encoding="utf-8")
        elif fmt == "xlsx":
            import openpyxl
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "DAG结果"
            ws.append(["序号", "数据源"] + extracted_keys + ["状态", "错误信息"])
            for r in all_results:
                extracted = r.get("extracted") or {}
                ws.append([r.get("index", ""), r.get("source_ref", "")]
                          + [extracted.get(k, "") for k in extracted_keys]
                          + [r.get("status", ""), r.get("error", "")])
            wb.save(str(path))
        else:  # csv（默认，utf-8-sig 便于 Excel 直开）
            rows = [["序号", "数据源"] + extracted_keys + ["状态", "错误信息"]]
            for r in all_results:
                extracted = r.get("extracted") or {}
                rows.append([self._cell_safe(r.get("index", "")), self._cell_safe(r.get("source_ref", ""))]
                            + [self._cell_safe(extracted.get(k, "")) for k in extracted_keys]
                            + [self._cell_safe(r.get("status", "")), self._cell_safe(r.get("error", ""))])
            with path.open("w", newline="", encoding="utf-8-sig") as f:
                _csv.writer(f).writerows(rows)
        return str(path)

    async def _http_callback(self, task, all_results: list[dict], node: dict) -> None:
        """DAG 端节点 HTTP 回调：把结果摘要 POST/GET 到回调地址。"""
        import httpx
        url = (node.get("callback_url") or "").strip()
        if not url:
            raise ValueError("回调地址未配置")
        method = (node.get("callback_method") or "POST").upper()
        payload = {
            "task_id": task.id,
            "task_name": getattr(task, "name", ""),
            "status": "success" if task.success_count else "failed",
            "count": len(all_results),
            "results": all_results[:50],  # 截断防超大
        }
        async with httpx.AsyncClient(timeout=httpx.Timeout(10.0)) as client:
            if method == "GET":
                resp = await client.get(url, params={"task_id": task.id, "count": len(all_results)})
            else:
                resp = await client.post(url, json=payload)
            resp.raise_for_status()

    # ── End：落库 ──

    async def _exec_end(self, node: dict, outputs: dict[str, list[ChainItem]],
                        edges: list[dict], task) -> list[ChainItem]:
        items = self._get_upstream_items(node["id"], edges, outputs)
        output_mode = node.get("output_mode", "save_to_db")
        mode_label = {"save_to_db": "落库", "export_file": "导出", "http_callback": "回调", "display_only": "仅展示"}.get(output_mode, output_mode)
        logger.info(f"[DAG-End] 输出方式={mode_label}, 共 {len(items)} 条")

        success_count = sum(1 for i in items
                           if i.results and i.results[-1].get("status") in ("success", "pending_review"))
        task.success_count = success_count
        task.failed_count = len(items) - success_count
        task.total_count = len(items)
        task.pending_count = 0
        task.progress_pct = 100
        store = self._store or self._engine._active_store
        store.update_task(task.id, {
            "success_count": success_count, "failed_count": task.failed_count,
            "total_count": task.total_count, "pending_count": 0, "progress_pct": 100,
        })

        # 结果存储（始终写，前端展示用）
        try:
            all_results = []
            for item in items:
                for r in item.results:
                    r["task_id"] = task.id
                    all_results.append(r)
            (self._store or self._engine._active_store).save_results(task_id=task.id, results=all_results)
            self._engine._emit_log("SUCCESS", f"[DAG-End] 结果写入: {len(all_results)} 条")
        except Exception as e:
            logger.error(f"[DAG-End] 结果写入失败: {e}")

        # 按输出模式决定是否落库
        if output_mode == "save_to_db":
            try:
                await self._engine._save_results_to_db(task)
                self._engine._emit_log("SUCCESS", "[DAG-End] 数据库落库完成")
            except Exception as e:
                logger.error(f"[DAG-End] 落库失败: {e}")
        elif output_mode == "export_file":
            try:
                path = await self._export_file(task, all_results, node)
                self._engine._emit_log("SUCCESS", f"[DAG-End] 文件导出完成: {path}")
            except Exception as e:
                logger.error(f"[DAG-End] 文件导出失败: {e}")
                self._engine._emit_log("ERROR", f"[DAG-End] 文件导出失败: {str(e)[:120]}")
        elif output_mode == "http_callback":
            try:
                await self._http_callback(task, all_results, node)
                self._engine._emit_log("SUCCESS", f"[DAG-End] HTTP回调完成: {node.get('callback_url','')}")
            except Exception as e:
                logger.error(f"[DAG-End] HTTP回调失败: {e}")
                self._engine._emit_log("ERROR", f"[DAG-End] HTTP回调失败: {str(e)[:120]}")

        return items
