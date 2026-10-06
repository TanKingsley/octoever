"""ASR 模型擂台 —— 同音频 / 同机器 / 同口径，每个模型各起独立进程。

为什么要有这个脚本
------------------
2026-10-07 的选型是**量出来的**，不是查出来的。网上关于「SenseVoice 占多少内存」
的说法从 200MB 到 1.2GB 都有，**没有一个可用**；而且磁盘体积和驻留内存**不是一回事**
（74MB 的包和 155MB 的包，内存差 2.4 倍）。⇒ 换模型/换运行时之前，先跑这个。

口径（⛔ 改了就没法跟记录里的数比）
----------------------------------
  · 内存取 `ps -o rss=` 的**当前**驻留，⛔ 不用 `resource.ru_maxrss`
    （那是**进程生命期峰值、单调不减** ⇒ 多次读数相同是伪影，不是证据 —— 踩过这个坑）
  · **每个模型一个独立进程**：同一进程串着量会互相污染
  · 每段音频跑 3 次取 p50
  · `NUM_THREADS` 显式给（默认 4）：不显式给的话，模型载入路径会把线程数改掉，
    而且载入之后再 `torch.set_num_threads()` **压不回来**。

用法
----
    python scripts/probe-asr-models.py <kind> <model_dir>
      kind ∈ sense_voice | paraformer | zipformer_ctc
      model_dir = 解包后的模型目录（内含 tokens.txt 与 *.onnx）

模型包下载（release 里 asset 名就是目录名）
------------------------------------------
    REL=https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models
    curl -fL -o m.tar.bz2 $REL/sherpa-onnx-paraformer-zh-small-2024-03-09.tar.bz2
    tar xjf m.tar.bz2
    NUM_THREADS=4 python scripts/probe-asr-models.py \
        paraformer sherpa-onnx-paraformer-zh-small-2024-03-09

音频输入
--------
记录里的 4 段测试音频是 macOS 合成的**已知时长**中文语音（⛔ 只能量延迟，
不能判质量 —— TTS 太干净）：

    say -o t.aiff "帮我查一下上个月华东区的销售额，按城市分组，只看前十个。"
    afconvert -f WAVE -d LEI16@16000 -c 1 t.aiff t.wav

Linux 上要重测：记录里所有数字都来自 macOS arm64 / 实际 4 线程。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import wave
from pathlib import Path

import numpy as np

AUDIO = Path(os.environ.get("ASR_PROBE_AUDIO", "/tmp/asr-probe/audio"))
WAVS = ["t03", "t05", "t10", "t20"]

# 参考原文 —— 只用于粗看，⛔ 不是质量判据
SRC = {
    "t03": "帮我看一下今天的订单量。",
    "t05": "上个月的销售额按区域拆一下，只要前五名就行。",
    "t10": "帮我查一下上个月华东区的销售额，按城市分组，只看前十个，并且把环比增长率也带上。",
    "t20": (
        "帮我查一下上个月华东区的销售额，按城市分组，只看前十个，并且把环比增长率也带上。"
        "同时对比去年同期，把增长最快的三个城市单独列出来，最后告诉我哪个城市的客单价最高。"
    ),
}

# 三个工厂的第一个参数名不一样：from_paraformer 叫 paraformer，另两个叫 model
BUILDERS = {
    "sense_voice": ("from_sense_voice", "model", {"use_itn": True, "language": "zh"}),
    "paraformer": ("from_paraformer", "paraformer", {}),
    "zipformer_ctc": ("from_zipformer_ctc", "model", {}),
}


def cur_rss_mb() -> float:
    """当前驻留内存（MB）。⛔ 别换成 ru_maxrss —— 那是峰值，见模块 docstring。"""
    out = subprocess.check_output(["ps", "-o", "rss=", "-p", str(os.getpid())], text=True)
    return round(int(out.strip()) / 1024, 1)


def find_model(md: str) -> tuple[str | None, str | None, int]:
    """递归找 onnx 与 tokens.txt。优先 int8 —— 这是内存擂台，fp32 没意义。"""
    onnx, toks = [], []
    for root, _, files in os.walk(md):
        for f in files:
            if f.endswith(".onnx"):
                onnx.append(os.path.join(root, f))
            elif f == "tokens.txt":
                toks.append(os.path.join(root, f))
    onnx.sort(key=lambda p: (".int8." not in os.path.basename(p), len(p)))
    return (onnx[0] if onnx else None), (toks[0] if toks else None), len(onnx)


def read_wav(path: str) -> tuple[np.ndarray, int]:
    """只用标准库读 16k/mono/pcm16 —— ⛔ 不引 librosa/soundfile，保住"无 torch"这个前提。"""
    with wave.open(path, "rb") as w:
        if w.getframerate() != 16000 or w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError(
                f"{path}: 需要 16k/mono/pcm16，实际 "
                f"{w.getframerate()}Hz/{w.getnchannels()}ch/{w.getsampwidth() * 8}bit"
            )
        sr = w.getframerate()
        raw = w.readframes(w.getnframes())
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0, sr


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(__doc__)
        return 2
    kind, md = argv[1], argv[2]
    if kind not in BUILDERS:
        print(f"未知 kind: {kind}（可选 {', '.join(BUILDERS)}）")
        return 2

    import sherpa_onnx

    fn, argname, extra = BUILDERS[kind]
    onnx, toks, n_onnx = find_model(md)
    if not onnx or not toks:
        print(f"❌ {md} 里找不到 onnx/tokens.txt（onnx={n_onnx}）")
        return 1

    r: dict = {
        "kind": kind,
        "model_dir": os.path.basename(os.path.normpath(md)),
        "onnx": os.path.basename(onnx),
        "n_onnx_in_pkg": n_onnx,
        "num_threads": int(os.environ.get("NUM_THREADS", "4")),
        "rss_before": cur_rss_mb(),
    }
    r["pkg_disk_mb"] = round(
        sum(os.path.getsize(os.path.join(rt, f)) for rt, _, fs in os.walk(md) for f in fs)
        / 1024 / 1024,
        1,
    )

    kw = {argname: onnx, "tokens": toks, "num_threads": r["num_threads"], **extra}
    t0 = time.time()
    rec = getattr(sherpa_onnx.OfflineRecognizer, fn)(**kw)
    r["load_s"] = round(time.time() - t0, 2)
    r["rss_after_load"] = cur_rss_mb()

    r["runs"] = {}
    for k in WAVS:
        wav = AUDIO / f"{k}.wav"
        if not wav.exists():
            continue
        y, sr = read_wav(str(wav))
        dur = round(len(y) / sr, 2)
        ts, text = [], ""
        for _ in range(3):
            t0 = time.time()
            st = rec.create_stream()
            st.accept_waveform(sr, y)
            rec.decode_stream(st)
            ts.append(round(time.time() - t0, 2))
            text = st.result.text
        ts.sort()
        r["runs"][k] = {
            "dur_s": dur,
            "times": ts,
            "p50": ts[len(ts) // 2],
            "rtf": round(ts[len(ts) // 2] / dur, 3),
            "text": text,
            "text_len": len(text),
            "src_len": len(SRC.get(k, "")),
        }
        if k == WAVS[0]:
            r["rss_after_first"] = cur_rss_mb()

    r["rss_end"] = cur_rss_mb()
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
