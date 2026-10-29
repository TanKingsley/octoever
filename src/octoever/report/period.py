"""报告期次（S1）——「这份报告的数字覆盖哪段时间」。

## 为什么它不能是一个字符串

`period` 原先只是一个**字符串直通标题**（`title_vars={"period": ...}`）。三个后果：

* 定期链路（`scheduler._run`）与 Agent 工具（`_report_generate`）**根本不传** ⇒
  `runner` 回落字面量「本期」⇒ 每周出一份「区域治安周报（本期）」，
  三份并排**看不出是哪一周**（`docs/report-pipeline-design.md` G3）；
* 正文与证据链里**没有任何一处**写明覆盖时间段；
* 叙述那一次模型调用也拿不到期次，只能写「当前」。

⇒ 期次 = **对象**（标签 + 起止 + 来源），由调用方给，一路传到
标题 / 每章数据区间 / 叙述 payload / `report_runs` 三列。

## 🔴 推导出来的期次要**如实标注来源**

`derive_from_cron` 是从计划的 cron **推**出上一完整周期的，**不是**从数据里读出来的
（指标执行器不回传时间窗口）。所以正文必须写明「（按计划周期推导）」——
否则一句「数据区间：10-20 ~ 10-26」会被读成"这些数就落在这几天"，
而指标可能用的是它自己的默认口径（如本月）。**不标注 = 用排版说谎。**

## 推不出来时**不阻断**

判不了的 cron 形状（列表 / 范围 / 步长 / dom 与 dow 同时受限）⇒ `Period()` 空对象
⇒ 标题与正文写「未识别时间区间」。⛔ **绝不回落「本期」**：
那是一个看起来像结论、其实是"我们不知道"的说法（用户 2026-10-29 拍板）。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

#: 推不出期次时的**逐字**文案（用例与用户都靠它认"这份报告没识别出时段"）。
UNKNOWN_TEXT = "未识别时间区间"

#: 计划周期推导的标注。🔴 与 `UNKNOWN_TEXT` 一样是**对外文案**，⛔ 别改成空串。
DERIVED_NOTE = "（按计划周期推导）"


@dataclass(frozen=True)
class Period:
    """一个期次。三态：人工给了标签 / 从 cron 推出来了起止 / 什么都没推出来。

    `label` 是给人看的期次名（「2026年第43周」），`start`/`end` 是**含端点**的
    ISO 日期。两者可以只有一个：人工只填了标签、或只推得出区间。
    """

    label: str = ""
    start: str = ""
    end: str = ""
    #: `""`（不知道）/ `"plan"`（按 cron 推导）/ `"manual"`（人工指定）。
    #: 🔴 只有 `"plan"` 会在正文里带 `DERIVED_NOTE` —— 它是推的，不是读的。
    source: str = ""

    @property
    def known(self) -> bool:
        return bool(self.start and self.end)

    def text(self) -> str:
        """给正文/证据链看的那句话：能说区间就说区间，否则标签，再否则「未识别」。"""
        if self.known:
            return f"{self.start} ~ {self.end}"
        return self.label or UNKNOWN_TEXT

    def title(self) -> str:
        """标题里 `{period}` 的替换值。⛔ 永远不回落到「本期」。"""
        return self.label or self.text()

    def note(self) -> str:
        return DERIVED_NOTE if self.source == "plan" else ""

    def line(self) -> str:
        """每章正文那一行（不含槽位自己的口径，见 `builder`）。"""
        return f"{self.text()}{self.note()}"

    def to_columns(self) -> dict:
        """`report_runs` 三列。⚠️ 长度截断与列宽一致（`models/report.py`）。"""
        return {
            "period_label": (self.label or "")[:64],
            "period_start": (self.start or "")[:10],
            "period_end": (self.end or "")[:10],
        }

    def to_dict(self) -> dict:
        return {"label": self.label, "start": self.start, "end": self.end,
                "source": self.source, "text": self.text()}


def as_period(value) -> Period:
    """把调用方给的 `str | Period | None` 归一成 `Period`。

    ⚠️ 空串**不是** `None`：人工路径传了空串意味着"用户没填期次"，
    仍然要写出「未识别时间区间」，⛔ 不能静默跳过那一行。
    """
    if isinstance(value, Period):
        return value
    text = str(value or "").strip()
    return Period(label=text, source="manual" if text else "")


#: cron 字段里的"通配"哨兵。与 `None`（**判不了**）刻意分开 ——
#: 把"`*`"与"看不懂"混成一个值，就会把 `0 8 * * 1,3` 当成"每天都跑"。
_ANY = -1


def _single(field: str) -> int | None:
    """字段是单个字面量数字 ⇒ 返回它；`*` ⇒ `_ANY`；其余（列表/范围/步长/名字）⇒ `None`。"""
    s = str(field or "").strip()
    if not s:
        return None
    if s == "*":
        return _ANY
    if s.isdigit():
        return int(s)
    return None


def derive_from_cron(cron: str, now: datetime | None = None) -> Period:
    """从 5 段 cron **推上一完整周期**（日 / 周 / 月三种标准形状）。

    判据是"能不能**唯一**确定一个自然周期"：能就推，不能就返回空 `Period()`。
    ⛔ 别用"近似"补：错的期次比没有期次糟 —— 没有期次读者知道要问，
    错的期次读者会当真。
    """
    parts = str(cron or "").split()
    if len(parts) != 5:
        return Period()
    _minute, _hour, dom, mon, dow = parts
    d, m, w = _single(dom), _single(mon), _single(dow)
    if d is None or m is None or w is None or m != _ANY:
        return Period()          # 月字段有值 / 列表 / 范围 / 步长 ⇒ 判不了
    # ⚠️ naive 本地时间：与计划的 cron 匹配口径（`scheduler._tick` 用
    # `time.localtime()`）**必须**一致，否则跨零点会推出一期之差的期次。
    today = (now or datetime.now()).date()      # noqa: DTZ005
    if d == _ANY and w == _ANY:
        day = today - timedelta(days=1)
        return Period(label=day.isoformat(), start=day.isoformat(),
                      end=day.isoformat(), source="plan")
    if d == _ANY and w != _ANY:
        end = today - timedelta(days=1)
        start = end - timedelta(days=6)
        year, week, _ = start.isocalendar()
        return Period(label=f"{year}年第{week}周", start=start.isoformat(),
                      end=end.isoformat(), source="plan")
    if d != _ANY and w == _ANY:
        last_prev = today.replace(day=1) - timedelta(days=1)
        start = last_prev.replace(day=1)
        return Period(label=f"{start.year}年{start.month}月", start=start.isoformat(),
                      end=last_prev.isoformat(), source="plan")
    return Period()              # dom 与 dow 同时受限（如 `1 * 1`）⇒ 判不了


def month_range(year: int, month: int) -> tuple[str, str]:
    """某月的起止 ISO 日期（含）。`derive_from_cron` 之外只给用例/接口复用。"""
    start = date(year, month, 1)
    end = (start.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    return start.isoformat(), end.isoformat()
