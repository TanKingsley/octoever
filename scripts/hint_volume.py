#!/usr/bin/env python3
"""量「屏幕上那段提示文字到底有多少字」—— 给 `docs/reports-ui-redesign.md` §3 用。

    python3 scripts/hint_volume.py frontend-agent/src/views/ReportsView.vue
    python3 scripts/hint_volume.py -l frontend-agent/src/views/ReportsView.vue   # 逐块

判据是**文字总量**，⛔ 不是"几处"：把三行长说明并成一行、把 L3 收进 `<details>`，
"处数"可以纹丝不动而屏幕轻一半；反过来把一句话拆成三个 span 会让"处数"翻倍。

⚠️ 两个已知口径，别拿它当精确还原：
1. **只数模板**（`<script>` 之前），注释里的说明不计。
2. 插值 `{{ ... }}` 数的是**表达式源码长度**，不是渲染后的长度。含 `v-for` / 长列表的块
   会明显偏高（例如 `{{ rows.join('、') }}`）——所以逐块看时，先看**没有插值**的那些，
   它们才是能靠改文案压下来的部分。
"""
import re
import sys
from html.parser import HTMLParser

CLS = "rpt-hint"


class _Count(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.cur = None
        self.blocks = []

    def handle_starttag(self, tag, attrs):
        if CLS in ((dict(attrs).get("class") or "").split()):
            self.cur = {"tag": tag, "depth": self.depth, "chars": 0, "text": []}
            self.blocks.append(self.cur)
        self.depth += 1

    def handle_endtag(self, tag):
        self.depth -= 1
        if self.cur is not None and self.depth <= self.cur["depth"]:
            self.cur = None

    def handle_data(self, data):
        if self.cur is None:
            return
        t = data.strip()
        self.cur["chars"] += len(t)
        self.cur["text"].append(t)


def main(argv):
    listing = "-l" in argv or "--list" in argv
    paths = [a for a in argv[1:] if not a.startswith("-")]
    if not paths:
        print(__doc__, file=sys.stderr)
        return 2
    for path in paths:
        src = open(path, encoding="utf-8").read()
        tpl = src[: src.index("<script")] if "<script" in src else src
        p = _Count()
        p.feed(tpl)
        total = sum(b["chars"] for b in p.blocks)
        if listing:
            for b in sorted(p.blocks, key=lambda b: -b["chars"]):
                body = re.sub(r"\s+", "", "".join(b["text"]))[:88]
                print(f"{b['chars']:5d}  {body}")
            print("---")
        print(f"{path}: {CLS} 块={len(p.blocks)}  文本字数={total}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
