"""看板卡片 → 一份正式报告（BR-3 的服务层）。

## 为什么抽成模块：现在有**两处**调用方

- `POST /reports/from-board`：人在报告屏上点「用看板生成」；
- `EmailScheduler.send_daily_report()`（🆕 BR-6）：定时日报改成**正式报告附件**。

两条路各抄一份时，漂掉的那份**不会报错** —— 最坏的一种漂法是其中一条不再按
"本人身份逐卡重算"，于是邮件里出现界面上被行级/列级权限裁掉的行（BR-1 那个洞
的形状：数据出去了，而所有请求都是 200）。

## 分工（⛔ 两处别混）

| 入参 | 谁算的数 |
|---|---|
| `/reports/generate` 的 `results` | **调用方自己算好**的（前端已经取过数） |
| 本模块 | **服务端按 `username` 的权限重算**（`curated_exec.run_card`） |

🔴 **绝不读 `board_card_result` 缓存**：那是别人算的、按别人的权限裁的行列，
拿它填槽位就是"界面上被裁掉的行，换个人生成报告时全在"，而且不报错。
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


class FromBoardError(Exception):
    """可映射成 HTTP 状态码的拒绝（`status` + 给人看的 `detail`）。

    ⚠️ 服务层不 import fastapi：定时日报那条路没有请求对象，也得能用同一份逻辑。
    """

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = int(status)
        self.detail = str(detail)


def result_slots(spec) -> list[tuple[str, str, str]]:
    """`[(章节.槽位, 章节, 槽位 label)]` —— **只列结果槽位**。

    🔴 卡片是"一组已经查出来的行"，只能填**结果槽位**（`SectionSpec.results`）。
    指标槽位要的是"一条指标定义"，让卡片去填它等于把结果伪装成口径 ⇒
    `bindings` 里指向指标槽位的键在这里一律判非法（400，⛔ 不静默忽略）。
    """
    from .spec import slot_key

    out: list[tuple[str, str, str]] = []
    for sec in spec.sections:
        for slot in sec.results:
            out.append((slot_key(sec.heading, slot.label), sec.heading, slot.label))
    return out


async def generate_from_board(spec, *, tenant_id: str, username: str, role: str,
                              board, card_ids, bindings: dict | None = None,
                              period: str = "", audit_ip: str = "",
                              purpose: str = "看板转正式报告",
                              source_note_prefix: str = "来源：",
                              narrative_timeout: float = 20.0) -> dict:
    """把看板上的若干张卡填进模板的**结果槽位**，生成一份正式报告。

    槽位映射：显式给的 `bindings` 优先；没给的只按**同名**自动配
    （槽位 label ≡ 卡片问题，去首尾空白后逐字相等）。⛔ 不按相似度猜 ——
    猜错的图比没图更误导，且读者看不出来（既有纪律：`auto_bind_by_label` 只认同名）。
    配不上就照旧 `⚠️ 缺数据`，缺口原因在 `gaps` 里逐条给。

    ⚠️ 权限不足 / 卡片没了 ⇒ **整单打回**（`FromBoardError(403/404)`）：
    ⛔ 不"跳过这张继续生成"—— 那会交出一份少一章的报告，而调用方以为全都带上了。
    """
    from ..utils.curated_exec import run_card
    from .runner import generate_report

    slots = result_slots(spec)
    if not slots:
        raise FromBoardError(
            400,
            f"模板《{spec.name}》没有「结果槽位」⇒ 看板卡片接不进来。"
            "卡片是一组已经查出来的行，只能填结果槽位；"
            "指标槽位要的是指标定义。请先在自定义结构里给某一章加一个结果槽位。")

    cards = {str(c.id): c for c in (board.cards or [])}
    picked = [str(c).strip() for c in (card_ids or []) if str(c).strip()]
    if not picked:
        raise FromBoardError(400, "至少选一张卡片（结果槽位要靠卡片填数）")
    unknown = [c for c in picked if c not in cards]
    if unknown:
        raise FromBoardError(
            400, f"这张看板里没有卡片 {'、'.join(unknown[:3])}")

    # ── 槽位映射：显式优先，其余只认同名 ─────────────────────────
    by_key = {k: (h, label) for k, h, label in slots}
    by_label = {label.strip(): k for k, _h, label in slots}
    mapping: dict[str, str] = {}          # 槽位键 → 卡片 id
    for raw_key, raw_card in (bindings or {}).items():
        key = str(raw_key).strip()
        cid = str(raw_card).strip()
        if key not in by_key:
            key = by_label.get(key, "")
        if not key:
            raise FromBoardError(
                400,
                f"「{raw_key}」不是这份模板的结果槽位"
                f"（可选：{'、'.join(k for k, _h, _l in slots)}）")
        if cid not in cards or cid not in picked:
            raise FromBoardError(
                400,
                f"槽位「{raw_key}」指向的卡片 {cid or '（空）'} 不在这张看板的已选卡片里")
        mapping[key] = cid
    for key, _h, label in slots:
        if key in mapping:
            continue
        want = label.strip()
        for cid in picked:
            if cid in mapping.values():
                continue
            if str(cards[cid].question or "").strip() == want:
                mapping[key] = cid
                break

    # ── 逐卡重算（本人身份） ────────────────────────────────────
    results: list[dict] = []
    sources: dict[str, str] = {}
    card_out: list[dict] = []
    notes: list[str] = []
    done: dict[str, str] = {}             # 卡片 id → qid（同一张卡只跑一次）
    for key, _heading, _label in slots:
        cid = mapping.get(key)
        if not cid:
            continue
        if cid in done:
            sources[key] = done[cid]
            continue
        card = cards[cid]
        r = await run_card(tenant_id, username, role, board.id, cid,
                           audit_ip=audit_ip, purpose=purpose)
        item = {"card_id": cid, "question": str(card.question or ""),
                "ok": bool(r.get("ok")), "qid": "", "rows": 0,
                "error": "" if r.get("ok") else str(r.get("detail") or "执行失败")}
        card_out.append(item)
        if r["status"] != 200:
            raise FromBoardError(r["status"], r["detail"])
        if not r.get("ok"):
            # 执行报错 / 语法不合法：这张卡填不了槽位 ⇒ 留缺口，原因逐条回报。
            continue
        qid = f"card:{cid}"
        done[cid] = qid
        item["qid"], item["rows"] = qid, int(r.get("row_count") or 0)
        sources[key] = qid
        results.append({
            "qid": qid,
            # ⚠️ 证据链里写**卡片问题**：读者要能对上"这一列数是看板上哪一卡算的"。
            "metric": str(card.question or f"卡片 {cid}"),
            "sql": str(r.get("sql") or ""),
            "columns": list(r.get("columns") or []),
            "rows": list(r.get("rows") or []),
        })
        order = [i for i, c in enumerate(board.cards) if str(c.id) == cid]
        notes.append(f"{source_note_prefix}看板《{board.name or board.id}》第 "
                     f"{(order[0] + 1) if order else '?'} 张卡"
                     + (f"（{str(card.question).strip()}）" if card.question else ""))

    unbound = [k for k, _h, _l in slots if k not in sources]

    out = await generate_report(
        spec, tenant_id=tenant_id, username=username,
        # 🔴 指标槽位**不绑**（卡片填不了指标槽位）⇒ 它们如实变成缺口。
        bindings={},
        period=str(period or "").strip(),
        trigger="board",
        results=results,
        sources=sources,
        # 与 `/generate` 同一条理由：这条路也在等一个请求（定时链路更短），
        # 反代/调度回合都会先断。
        narrative_timeout=narrative_timeout,
        # 文档脚注要能回答"这份数是从哪来的"；⛔ 不新增列（两腿迁移不值）。
        source_note="；".join(notes),
    )
    out["cards"] = card_out
    out["sources"] = dict(sources)
    out["unbound_slots"] = unbound
    return out
