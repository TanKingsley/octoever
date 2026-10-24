# 语音输入（ASR）选型探针记录

> 日期：**2026-10-07** · 机器：macOS arm64 / 8 核（`os.cpu_count()=8`，实际生效线程 4）
> 状态：**选型已定（`sherpa-onnx` + `paraformer-zh-small`）** · ✅ **已接进系统并打通闭环**（§8）
> · ⛔ **质量未验证**（全 TTS 合成音）
> 复现脚本：[`scripts/probe-asr-models.py`](../../scripts/probe-asr-models.py)

---

## §1 结论

**走 `sherpa-onnx` + `paraformer-zh-small`（包 74.3MB / 盘 79.5MB），稳态驻留 225.1MB。**

换成这个形状的理由不是"模型更小"，而是下面这条 —— 它是整份记录里最有价值的一个数。

## §2 杠杆在**运行时**，不在模型

| | 什么都没有、只 import | 说明 |
|---|---|---|
| `torch` + `funasr` | **494.9 MB** | 这就是"载入模型之前"的基线 |
| `sherpa-onnx`（onnxruntime） | **28.8 MB** | 同上 |

⇒ **任何 torch 方案起步就背 0.46GB 的债**，而 SenseVoice 这个模型本身是 901MB 的 fp32 权重
（`model.pt` 单文件 893MB）。所以"换个更小的模型"最多省模型那份；**换掉 torch 才是数量级的差别**。

## §3 实测对比（同机器 / 同 4 段音频 / 同 `ps -o rss=` 口径 / `NUM_THREADS=4`）

音频：macOS `say` + `afconvert` 合成的**已知时长**中文语音，2.39s / 4.95s / 9.15s / 18.58s。

| 方案 | 包(下载) | 盘 | 载入后 | **稳态** | 18.58s 音频 | 载入 | 标点 | 「前十个」 |
|---|---|---|---|---|---|---|---|---|
| torch FunASR `quantize=True` | 936 MB | 901 MB | — | **1788.6 MB** | 1.34s | 4.07s | ✅ | ❌ `前十0个` |
| sherpa SenseVoice int8 | 155.5 MB | 228 MB | 483.9 | **531.7 MB** | 0.36s | 0.99s | ✅ | ✅ `前10个` |
| ⭐ **sherpa paraformer-zh-small** | **74.3 MB** | 79.5 MB | 206.3 | **225.1 MB** | **0.14s** | 1.0s | ❌ | ✅ `前十个` |
| sherpa zipformer-ctc-small-zh-int8 | 48.2 MB | 60.4 MB | 245.8 | ⚠️ **585.3 MB** | 0.23s | 1.88s | ❌ | ✅ `前十个` |

**−87% 内存、快 10 倍、载入快 4 倍**，来自换运行时 + 换模型两件事的叠加。

> 顺带推翻了一个我们自己的假设：**文件体积和驻留内存不成比例** —— 74.3MB 的包和 155.5MB 的包，
> 内存差 **2.4 倍**（225 vs 532）。⇒ 只能靠量，⛔ 不能靠包大小排序。

## §4 候选清单（体积读自 release manifest，⛔ 未逐个实测）

| 包 | 下载体积 | 备注 |
|---|---|---|
| `zipformer-small-ctc-zh-int8-2025-04-01` | 20.3 MB | 流式（边说边出字），未测 |
| `zipformer-ctc-small-zh-int8-2025-07-16` | 48.2 MB | 已测，见 §3（内存增长，不选） |
| `paraformer-zh-small-2024-03-09` | 74.3 MB | ✅ **选定** |
| `moonshine-base-zh-quantized-2026-02-27` | 95.3 MB | 新架构，中文能力未证 |
| `sense-voice-…-int8-2024-07-17` | 155.5 MB | 已测 |
| `sense-voice-…-int8-2025-09-09` | 158.1 MB | 比上面新，未测 |
| `sense-voice-funasr-nano-int8-2025-12-17` | 179.0 MB | ⚠️ 见 §5.1 |
| `paraformer-zh-int8-2025-10-07` | 217.7 MB | 比 small 新、大概更准，**未测**（中间档，值得补测） |

## §5 反直觉的坑（都是量出来的，别凭名字/文档推断）

### 5.1 🔴 名字叫「nano」的那个**更大**

`sense-voice-funasr-nano-int8` = **179.0MB**，而**不加 nano** 的 `sense-voice-…-int8` = 155.5MB。
「nano」在这里指**架构名**（FunASR-Nano，需要 encoder + llm + embedding + tokenizer 四个文件），
**不是"更小"**。⇒ 一度把它当成"更小的候选"是我读名取义。

### 5.2 🔴 `torch.set_num_threads()` 在载入模型之后**失效**

8 核机器上，干净进程里 `get_num_threads()` = 6、`set(8)` 后读回 8（正常）；
但**载入 FunASR 模型之后**读回 **4**，此时再 `set(cpu_count())` **读回仍是 4**。
`librosa` 先后导入都不影响（已排除）。⇒ **FunASR/SenseVoice 在载入或推理路径里自己动了线程数，
并且压住了运行时的 setter**（未定位到具体位置）。
⇒ **线程数必须在进程启动前用 `OMP_NUM_THREADS` 之类的环境变量定死**，⛔ 不能靠运行时 API。

### 5.3 🔴 `quantize=True` 生效，但"生效"是从内存看出来的

torch 侧实测：`quantize=True` 稳态 1788.6MB vs 不带 2323.2MB ⇒ **省 535MB（−23%）**，
代价是推理 **慢 25%**（p50 1.23s vs 0.98s）。
⚠️ 单看耗时/输出**看不出它生效**（两次输出逐字相同）—— 只有内存能证明。

### 5.4 🔴 容器 memory limit 要照**峰值**给，不是稳态

torch 侧 `ru_maxrss` 峰值 **3127.8 MB**（载入时展开 fp32 权重 + 量化转换），
而稳态只有 1788.6MB。⇒ `limit=2G` 的容器会在**启动瞬间**被 OOM 杀掉，
现象是"平时好好的、一重启就死"。

### 5.5 🔴 zipformer 的稳态**不可信**

`载入后 245.8 → 首次推理 285.3 → 跑完 585.3 MB`（12 次推理 +340MB）。
要么 allocator 增长、要么泄漏，**未定位**。对连续跑几天的服务这是致命的 ⇒ 不选，
且在查明之前⛔ 别把它当"更小的选项"拿回来。

### 5.6 标点：只有 SenseVoice 自带

| 模型 | 标点 |
|---|---|
| SenseVoice（torch 与 onnx 两版都是） | ✅ 自带 |
| paraformer-zh-small / zipformer-ctc | ❌ 无（纯声学模型，标点通常另配 CT-Transformer） |

对喂 LLM 影响不大；**但若把转写文本回显到输入框让人核对，可读性明显变差**。
这是 SenseVoice 相对 paraformer 唯一还守着的优势，价钱约 **+307MB**。

### 5.7 🔴 `use_itn` 会改写数字，而且判据容易写错

同一句 `只看前十个`：
- torch FunASR 版吐出 **`只看前十0个`** ← 真错（凭空多一个 `0`）
- sherpa SenseVoice(onnx) 版吐出 **`只看前10个`** ← **正确的 ITN**（十→10）
- paraformer / zipformer 吐出 **`只看前十个`** ← 不做 ITN

⚠️ 我一开始写的判据把这两个混为一谈（凡是出现数字就判"串了 0"），**把正确答案判成了错**。
⇒ 判 ITN 必须区分「规范化」和「多插字符」两件事。

### 5.8 🔴 长度法只能排除**截断**，不能证明**正确**

torch 版 t20 的 `text_len == src_len == 81`，看起来"逐字吻合"，
实际是**多插一个 `0`、少一个逗号**，**正好抵消**。
⇒ 别拿长度相等当"转写无误"的证据（同族毛病见 `docs/` 里那份假绿陷阱清单）。

## §6 ⚠️ 未验证（⛔ 别当已验）

| # | 项 | 说明 |
|---|---|---|
| 1 | 🔴🔴 **真实语音的质量** | **零验证**。§3 全部来自 TTS 合成音，干净得不真实。而 `paraformer-zh-small` 是候选里参数最少的，**最可能在带噪/口音/语速快的真人语音上崩**。⇒ 本记录足以支持**内存选型**，**不足以支持上线** |
| 2 | 🔴 **Linux x86** | 全部数字要重测（线程行为、内存、ITN 都可能不同）。§3 是 macOS arm64 |
| 3 | 线程数 | 4 线程是"被压下来的结果"，不是最优值；`OMP_NUM_THREADS` 定死后可能更快 |
| 4 | 中间档 | `paraformer-zh-int8-2025-10-07`（217.7MB）未测 |
| 5 | zipformer 内存增长 | 未定位 |
| 6 | 接进系统 | 尚未做：`/health` 就绪探针、启动预热（载入 1.0s）、音频格式约定的落点 |

## §7 对本仓的落点（尚未实施）

- **sidecar 模板现成**：[`src/octoever/reranker_service.py`](../../src/octoever/reranker_service.py)
  （独立进程 + `GET /health` + `POST /rerank`）。⚠️ 端口 **8002 已被 reranker 占用**。
- **依赖面是小增量**：`rapidocr-onnxruntime==1.4.4` 已在 `requirements.txt` ⇒ **onnxruntime 本就装着**，
  加 `sherpa-onnx` 不动大件。
- **可配项天然是这个形状**：换模型 = 换一个目录 + 一个 factory 名（见脚本里的 `BUILDERS` 映射表），
  ⛔ 不需要另设计一套配置结构。⚠️ 但模型是**载入期**加载的 ⇒ 改配置必须**重启进程**，不能热切。

## §8 ✅ 已落地（2026-10-07 同日，本文档写完之后）

侧车 = [`src/octoever/asr_service.py`](../../src/octoever/asr_service.py)，形状照 `reranker_service.py`。
端口 **8003**（8002 是 reranker）。配置块加在 `config.py` 的 Reranker 之后：`asr_service_url` /
`asr_port` / `asr_model_kind`（默认 `paraformer`）/ `asr_local_dir`（默认 `data/models/paraformer-zh-small`）
/ `asr_num_threads`。依赖 `sherpa-onnx==1.13.8` 进 `requirements.txt` + `pyproject.toml` 的
`dependencies`（**不进** `docs` extras —— 它不是文档解析件）。

**闭环实测**（同一台 macOS arm64，仓内 `.venv`，`OMP_NUM_THREADS=4`）：

| 项 | 值 |
|---|---|
| 载入 | **1.05 s**（日志实测） |
| RSS 载入后 / 推理后 | **266.2 MB / 268.4 MB** |
| 6.293 s 音频 | **53 ms**（≈ 119× 实时） |

⚠️ **这里是 266MB 不是 §3 的 225.1MB** —— 两个数都对，**口径不同**：§3 是探针进程（只有
`sherpa_onnx` + stdlib），这里是**真服务**（还压着 numpy / fastapi / uvicorn / pydantic）。
⇒ 引用内存数时**必须连口径一起说**，否则两个都真实、却互相矛盾。

转写结果（`say` 合成音）：

```text
源  ：帮我查一下上个月华东区的销售额，按城市分组，只看前十个。
出  ：帮我查一下上个月华东区的销售额按城市分组只看前十个
```

**逐字无错**，丢的只是标点（§5.6：paraformer 是纯声学模型），且不做 ITN（`前十个` 不被改成 `前10个`）。
⚠️ 仍然**全 TTS** —— §6 第 1 条不变，**不足以支持上线**。

判据：`tests/test_asr_service.py` 16 条用例 / 6 条变异**全红**（`scripts/mutate.py` 实跑）。
该文件只测**不需要模型**的那几层（格式闸门 / 就绪面 / 标签剥离），⛔ 不测识别质量。
