# 一次性验证装置进仓（变异跑法 + 前端结构检查）

> 起因（2026-09-28，用户原话）：「把#17#18的都出下方案稿，然后再去落地」。
> #17 登记的原话：「**四个变异/结构验证脚本仍散落 `/tmp`，没进仓库**（`/tmp/catalog_mutate.py` 等）——
> 换会话就没了。本仓对 `/tmp` 有两条硬教训：陈旧备份会盖回改动、符号链接叠加层丢过未提交的 `app.js`」。
> 本稿是该批的**权威设计稿**：收编哪一半、丢哪一半、以及**为什么不能原样照搬**。

---

## §0 缺口是什么（先把事实摆齐）

### 0.1 真实规模比登记的那条大

设计稿 `agent-workbench-design.md:1304` 点名的是**四个**（`catalog_mutate.py` /
`config_write_mutate.py` / `step2b_struct_check.js` / `step2b_mutate.sh`）。
本轮现查 `/tmp`，**同名同族的还有一大串** —— 顶层 `*.py` / `*.js` / `*.sh` 共 **62 个**，
另有 **19 个**是整份源码副本的备份（`*_bak*` / `d_mut_*.bak` / `*.orig`，加上 `mut_*_bak/` 一族共 81 项）。
它们按形状只有三类：

| 类 | 例 | 数量 | 形状 |
|---|---|---|---|
| **A · py 变异跑法** | `catalog_mutate.py` `config_write_mutate.py` `bh_mutate.py` `write_tools_mutate.py` `mut_await.py` `mut_alembic.py` `mut_notice.py` `mut_snapshot.py` | **9** | 一个 `MUTATIONS: list[(名字, 原文, 改成)]` + 同一套备份/还原装置 |
| **B · js 结构检查** | `step2b_struct_check.js` `step5_struct_check.js` `trace_struct_check.js` | 3 | `@vue/compiler-sfc` + `@babel/parser` 真解析 SFC，逐条 `assert` |
| **C · js 变异驱动** | `step2b_mutate.sh` `step5_mutate.sh` `taskcard_mutate.js` | 3 | `perl -0pi -e` 改文件 + 跑 B 类脚本 + 还原 |
| **D · 备份** | `catalog_mutate_bak.py`（84 KB = `loader.py` 整份） `d_mut_app.js.bak`（306 KB = `app.js` 整份） | ~19 | **不是脚本，是源码副本** |

### 0.2 三条**现查**出来的硬事实

1. **A 类的装置是逐字重复的。** 9 个脚本各自实现了同一件事：备份 → 逐条替换 → 跑 pytest →
   期望红 → **立刻还原** → 全跑完 `cmp` 逐字节校验 → 复跑全绿；且都写着同一句纪律
   「⛔ 绝不用 `git checkout`」。**唯一实现的纪律在这里被破了九次。**
2. 🔴 **装置里有一处普遍缺陷：没有唯一性检查。** 全部 9 个都是
   `assert old in orig` 之后 `orig.replace(old, new, 1)` —— 只保证「找得到」，
   **不保证「只出现一次」**。这正是本仓 `false-green-test-traps` 第 21 条
   （*变异改到别处的同一段文本 ⇒ 自己骗自己*）。
   作者是知道的：`catalog_mutate.py` 的 B18 上方留着手写注释
   「⚠️ 同一行在这份文件里有 4 处 ⇒ 变异串必须带上独一无二的**上文**」——
   **知道，但只能靠人肉守**。通用器必须机械地守住它（§2）。
3. 🔴 **B 类是 `frontend-agent` 唯一真检查。** 该工程**没有** eslint / vitest
   （`ci.yml:95-96` 明写「写了就是 `command not found` 直接红」），
   ⇒ 这 **110 条断言**（step2b 51 / step5 33 / trace 26，本轮实测）是那半个前端仅有的结构性证据。

### 0.3 四个必须先说清的判据

- **B 类的断言绑在绝对路径上**：`/tmp/step2b_struct_check.js:7`
  `const ROOT = '/Users/changc_cq/OctoEver/frontend-agent'`，
  `step5` 同形，`trace` 更彻底（`:14/:86/:135/:151/:184` 五处写死）。
  ⇒ **原样拷进仓库会在 CI 上立刻炸**，去硬化是搬家的**前置**，不是顺带。
- **B 类的依赖没写进 `package.json`**：`frontend-agent/package.json` 的
  `dependencies` 只有 `vue`、`devDependencies` 只有 `@vitejs/plugin-vue`
   —— `@vue/compiler-sfc` 与 `@babel/parser` 今天是**骑传递依赖**跑起来的。
   ⇒ 一次依赖提升就可能让 110 条断言**静默失效**（`require` 抛错，而不是断言红）。
- **`step2b` 今天就是红的**，且是**过期期望**不是回归：唯一那条
  `❌ ① cfg-grp 组数 = 6（实际 5）` —— 「环境变量」组已于 2026-09-26 整格删除（`§4.5`），
  组数 6→5 是**合法**的。搬家必须连同这条期望一起改，**并重验它的变异**（§5）。
- **测试 job 里没有 node_modules**：`ci.yml` 的 `test` job 只装 Python，
  既有的 `test_portal_templates_compile.py` 因此在 CI 里走 `pytest.skip`
  （`tests/test_portal_templates_compile.py:170-172`）。⇒ 若把 B 类塞进 pytest，
  **它照样在 CI 里 skip**；要真进 CI，得挂到 `frontend-agent` job（那里已经有 `npm ci`）。

---

## §1 判据与红线

| 红线 | 理由 |
|---|---|
| ⛔ **D 类（备份）一律不进仓** | 它们是**整份源码副本**（84 KB / 306 KB）。把源码副本提交进仓库，正是「陈旧备份会盖回改动」那条教训的**复刻**：下一个会话的人 `cp` 回来就是一次静默回滚。它们今天的作用（崩溃时兜底还原）由通用器**把原文读进内存**替代 —— `git` 本身就是那份副本。 |
| ⛔ **不重写 B 类的断言** | 那 110 条是**在原本的形态下被变异验证过**的（20/20 红）。重写成 pytest 形态会让「已验证」这件事**失效**，而要重新挣回它就得把 20 条变异再跑一遍。⇒ 搬家的原则是**原样搬迁 + 去硬化**，⛔ 不是重写。 |
| ✅ **变异数据放在「它必须打红的那个测试文件」里** | 与既有 `_EXPECT_COUNT` / `_KNOWN_BAD` 同一条：**数据挨着判据**。写成独立的规格目录 ⇒ 三年后「docstring 说的变异」与「规格里的变异」是两份来源（本仓 `_pack_blockers` 反漂移那条的同一个病）。 |
| ✅ **通用器必须机械守住唯一性** | 见 §0.2 第 2 条。`count(old) != 1` ⇒ **当场拒绝并报错**，⛔ 不是「改第一个算数」。 |
| ✅ **通用器绝不 `git checkout`** | 沿用 9 个脚本逐字重复的那条纪律；通用器用「读进内存 + 每条立刻写回 + 收尾 `cmp` 逐字节」。 |

---

## §2 交付物 ①：`scripts/mutate.py`（通用变异跑法）

### 2.1 契约

```
python scripts/mutate.py tests/test_mcp_ext_catalog.py          # 读该文件里的 MUTATIONS
python scripts/mutate.py tests/test_agent_config_api.py -v      # 打印每条红的用例名
python scripts/mutate.py --list tests/…                         # 只列不跑
```

- **输入**：一个测试文件（判据）。变异清单由**它自己的**模块级 `MUTATIONS` 提供（§3）。
- **被改的文件**：默认从每条变异的 `target` 键取（相对仓根路径）。
- **每条的动作**：① 断言 `orig.count(old) == 1` —— **不满足即整条拒绝，且计入失败**；
  ② 写入；③ 跑 `pytest <判据文件> -q --no-cov`；④ **绿 = 这条变异无效**（记为 ❌「没红」）；
  ⑤ **立刻**把原文写回（⛔ 不复用旧副本、⛔ 不等到收尾才还原）。
- **收尾**：① 对每个被改文件 `cmp` 逐字节校验还原成功（不等即退 2）；② **复跑判据文件全绿**
  （证明这轮没留下任何改动）；③ 打印统计，有任意一条 ❌ 即退 1。
- **入参校验**：判据文件里没有 `MUTATIONS` ⇒ 退 1 并明说；`target` 文件不存在 ⇒ 退 1。
- ⛔ **不进 CI**：每条变异是一次完整 pytest 进程（参考：31 条 ≈ 数分钟）。这是**人工**装置。

### 2.2 为什么值得做成一个文件

- 9 份装置合成 1 份 ⇒ 下次改纪律（比如加唯一性检查）只改一处。本轮就已经证明这条不是空话：
  §0.2 第 2 条那个缺陷是 9 份共同持有的，**修 9 次 vs 修 1 次**。
- 装置**自身**有测试（`tests/test_mutate_harness.py`）：喂一个假判据 + 一条**找得到但不唯一**的
  变异 ⇒ 必须报错；一条**恒绿**的变异 ⇒ 必须判「没红」并退 1；正常一轮 ⇒ 收尾之后
  **被改文件逐字节等于原文**。⛔ 装置自己不被变异验证 = 它给的「全红」结论不可信。

---

## §3 交付物 ②：`MUTATIONS` 常量的形状

放在判据测试文件的**模块级**（与 `_EXPECT_COUNT` 同处）。本仓已有模块级常量的先例
（`TENANT = "default"` 等遍布 `tests/`），⛔ 不引入新机制。

```python
# 变异清单 —— 每条都必须让本文件的用例**当场红**（本仓铁律：没红的用例是空用例）。
# 形如 (名字, 被改文件相对仓根, 原文, 改成)；⛔ 原文必须在文件里**恰好出现一次**。
MUTATIONS = [
    ("B11 装配侧不再看 space_disabled（装配与目录就此分家）",
     "src/octoever/mcp_ext/loader.py",
     '                        by_remote=by_remote, space_disabled=space_disabled,\n'
     '                        remote_ready=True,',
     '                        by_remote=by_remote, space_disabled=(),\n'
     '                        remote_ready=True,'),
]
```

- 四元组比原来的三元组多一个 `target` —— 通用器要能自己找到被改文件。
- 注释与 docstring 的分工：docstring 讲**这条用例在钉什么**，`MUTATIONS` 讲**怎么把它打红**。
  两者在同一个文件里 ⇒ 改一处会看见另一处。
- ⚠️ 如实登记：`MUTATIONS` 里的串来自某个提交时点的源码上下文。源码一改，锚就可能失效 ——
  **失效的形状是明确的**（`count != 1` ⇒ 报错），⛔ 不是静默跳过。

**本批内联哪几批**（其余按 §6 登记）：设计稿 `agent-workbench-design.md:1289-1294` 那张表
点名的两批 —— `tests/test_mcp_ext_catalog.py`（20 条）与 `tests/test_agent_config_api.py`（11 条）。
内联后**必须真跑一遍**（§7-4），跑绿才说明它们今天仍然成立。

---

## §4 交付物 ③：前端结构检查的归宿

### 4.1 搬去哪：`frontend-agent/checks/`

```
frontend-agent/checks/step2b_struct_check.js      ← 从 /tmp 原样搬 + 去硬化
frontend-agent/checks/step5_struct_check.js
frontend-agent/checks/trace_struct_check.js
frontend-agent/checks/README.md                  ← 三个脚本各钉什么、怎么跑、怎么变异
```

理由（逐条）：
- **依赖在那儿**：`@vue/compiler-sfc` / `@babel/parser` 只有在 `frontend-agent/node_modules`
  下才解析得到，脚本本来也就是这么 `require` 的。
- **去硬化是搬家前置**：`ROOT` 改成 `path.join(__dirname, '..')`，
  仓根改成 `path.join(ROOT, '..')`；`trace` 那五处写死路径逐个换成相对推导。
  ⚠️ 这一步**必须靠跑一遍验证**：写错相对路径的表现是「读到别的文件」或直接抛异常，
  ⛔ 不是断言红。
- 🔴 **顺带补 `package.json`**：把 `@vue/compiler-sfc`、`@babel/parser` 提为
  `devDependencies` —— 它们今天是**传递依赖**（§0.3），一次提升就可能让 110 条断言静默失效。
  ⚠️ 这会改 `package-lock.json`，需 `npm install` 一次，且 CI 的 `npm ci` 要求锁文件一致。

### 4.2 怎么被跑：**挂到 `frontend-agent` CI job**，⛔ 不走 pytest

三轮对比：

| 方案 | 在 CI 里 | 判定 |
|---|---|---|
| 塞进 `tests/`（内联 JS 串，照 `test_portal_templates_compile.py`） | ❌ **skip** —— `test` job 不装 node_modules（§0.3） | ⛔ 把一个今天还能跑的人工检查换成一个**永远 skip 的假闸门**，是本仓最恨的形状 |
| 挂到 `frontend-agent` job（那里已有 `npm ci`） | ✅ 真跑 | ✅ **推荐** |
| 两者都做 | ✅ | 冗余，不做 |

具体（**落地时按此执行**）：`frontend-agent/package.json` 加一条
`"test": "node checks/run_all.js"`（🆕 一个 ~15 行的汇总器：每个检查**另起一个进程**跑，
任一红即以非 0 退出），`ci.yml` 的 `frontend-agent` job 在 `Build` **之前**加一步
`npm run test`。

📌 与草稿的两处出入，如实登记：① 调用写成 `npm run test` 而不是裸 `node checks/run_all.js`
—— 与同胞 `frontend-crawl` / `frontend-extraction`（都是 `npm run test`）同形，且
`npm test` 对人也可发现；② 顺手改掉了该 job 头部的注释「本工程**没有** eslint / vitest，
所以这里不写 `npm run lint` / `npm run test`」—— 那句话在加了 `test` 之后**变成了假话**，
⛔ 不能留着（新注释点明「有 `npm run test`，但它**不是**单元测试，这个工程至今没有测试运行器」）。
该 job 原有的「**别用 `|| true` 糊过去**」那条纪律不变，本步是同一条：红就是红。
🔴 步骤放在 `Build` 前：它只读源码、**不写任何东西** ⇒ 不会污染下面那条 `dist` 一致性闸门。

⚠️ **代价如实登记**：这一步会把 `step2b` 那条过期期望（§0.3 第 3 条）**在 CI 上钉红**，
所以 §5 必须先做完。且今后源文件的合法改动（删一个组、搬一屏）都可能让它红 ——
**这正是它该有的行为**（它本来就是「结构契约」的守卫），但要在 README 里说清
「红了先看是不是合法权益变更，再改期望；改期望必须重跑对应变异」。

---

## §5 先修：`step2b` 那条过期期望 + 重验它的变异

- 改动：`step2b_struct_check.js` 里 `cfg-grp 组数 = 6` → `= 5`，
  并在该断言旁写明**为什么是 5**（「环境变量」组 2026-09-26 整格删除，`agent-workbench-design.md §4.5`）。
- 🔴 **必须重验它的变异**：`step2b_mutate.sh` 的 **M2**（删掉整个新组）与 **M3**（在新组前插占位组）
  都直接钉这条断言。期望值一改，**必须在改后的脚本上把 M2 重跑一遍确认仍红** ——
  ⛔ 不重验就等于「我改了一个我自己没测过的数字」。

### 🔴 §5.1 落地实测：草稿那句「M3 在 5 组下依然只破顺序」**是错的**

草稿原文断言：「M3 的注释那句『只破顺序，不破组数』在 5 组下依然成立（插入占位组仍是 6 ⇒
破的是顺序）」。**跑一遍就推翻了**（2026-09-28 实测，三条全部执行、逐字节还原、复跑 51 条全绿）：

| 变异 | 期望 | 实测 |
|---|---|---|
| M2 删掉整个新组 | 红 | ✅ 红 **4** 条：组数(=4) · 有「外部能力包」组 · 紧跟「技能」之后 · 提取器取到了那个 details |
| M3-旧 前插占位组 | 「只破顺序」 | ⚠️ 红 **2** 条：**组数(=6)** + 顺序 —— 组数那条**也红了** |
| M3-新 **交换两组先后** | 「只破顺序」 | ✅ 红 **恰好 1** 条：`它紧跟「技能」之后（技能 #2、外部 #1）` |

**错在哪**：插占位组的**唯一理由**当年正是「把组数保住 6」——那时期望值是 **6**，插一个占位
⇒ 6，所以只有顺序被破。期望值改成 **5** 之后，同一个动作得 **6** ⇒ **组数断言被同时触发**，
它**不再隔离**顺序断言。草稿把一个「依赖于旧期望值」的性质当成了与期望值无关的性质。

⇒ **落地改法**：能**单独**证明顺序断言非空的是 **M3-新 = 把「技能」组整块与「分组 2b」整块
（含注释）对调** —— 组数恒为 5，被翻的只有次序。顺序断言的判定力由它单独背书，
⛔ 别再退回「插占位」那种形态（它现在只能充当一条普通的「能红」变异）。
判决与可复现的变异串记在 `frontend-agent/checks/README.md`。

---

## §6 不做 / 登记（诚实清单）

1. **不把 D 类备份搬进仓**（§1）。
2. **不把其余历史批次的变异数据一次性内联**（还有 `bh_mutate.py` / `write_tools_mutate.py` /
   `mut_await.py` / `mut_alembic.py` / `mut_notice.py` / `mut_snapshot.py` /
   `mut_notify_mig.py` / `mut_portal_notify.py` / `taskcard_mutate.js` 等）。
   理由：**通用器一旦在，下一个批次自动留下证据**；而历史批次的价值（「这批确实能变异打红」）
   已经逐条写进各自的设计稿表格里了。⚠️ **登记为待办**：将来任何一次碰这些文件，
   顺手把 `MUTATIONS` 内联进去即可。
   🆕 **2026-09-28 现况：这条待办已经基本做完**（批 ①，见 **§9**）—— 上列 8 个 py 驱动
   与 `taskcard_mutate.js` **都已内联**，js 侧还新加了通用器 `frontend-agent/checks/mutate.js`。
   ⛔ **只剩 `write_tools_mutate.py`**，而它**并没有丢**（§9.4 现查）⇒ 它是**纯搬运**、
   成本极低。别把本段当待办照抄，判据是 §9。
3. **不把 B 类塞进 `tests/`**（§4.2）。
4. ⚠️ **登记：`/tmp` 里仍有一批非验证类的一次性脚本**（`agent_layout_probe*.py`、
   `measure_prefix_cache.py`、`e2e_*.py`、`head_check*.py`）。本批**不处理** ——
   它们是探测/测量脚本，不是护栏，丢了不影响任何结论的正确性。
5. ⛔ **不改任何断言的判定内容** —— 本批只搬家 + 去硬化 + 修一条过期期望。

---

## §7 落地顺序

1. `scripts/mutate.py` + `tests/test_mutate_harness.py`（装置先自证）。
2. 把两批变异数据内联成 `MUTATIONS`（`test_mcp_ext_catalog.py` 20 条、
   `test_agent_config_api.py` 11 条）。
3. 前端三个 `struct_check.js` 搬进 `frontend-agent/checks/` + 去硬化 + `README.md` +
   `run_all.js` + `package.json` 补两个 devDependency（`npm install` 一次）。
4. **真跑**：`python scripts/mutate.py tests/test_mcp_ext_catalog.py`（20 条）
   与 `… test_agent_config_api.py`（11 条）—— 逐条必须红。
5. 修 `step2b` 的过期期望（6→5）并重验 M2/M3（§5 → **实测见 §5.1**）。
6. `ci.yml` 的 `frontend-agent` job 加一步（**落地写成 `npm run test`**，见 §4.2 的出入登记）。
7. 改 `docs/archive/agent-workbench-design.md:1304` 与 `:1327`（待办 #6）指向新家。

## §8 验证（**实际结果**，逐条现跑的）

- `tests/test_mutate_harness.py`：当时 **11 passed**；用装置**验证装置自己** ⇒ **3/3 红**
  （H1 去掉唯一性检查 · H2 去掉立即还原 · H3 把「绿=无效」反过来）。
  🆕 **2026-09-28 批 ① 扩到 `H1`~`H7` / 17 passed**（加了新形状的四条：多编辑原子性 ·
  跨文件复合 · red 未命中要报第三种结局 · red 命中的快路）⇒ **实测 7/7 红**、
  收尾逐字节还原、复跑 **17 passed**。🔴 这四条正是 §1.2 那次「收 red 字段」的**凭据** ——
  ⛔ 别把它们读成「装置自己的重复用例」。
- 两次人工变异跑法：**20/20 红**（`test_mcp_ext_catalog.py`）+ **11/11 红**
  （`test_agent_config_api.py`，其中 C4 的锚已烂、就地更新并注明），
  收尾 `cmp` 逐字节还原、复跑全绿。
  🔴 附带发现：旧装置的 `assert old in orig` 遇到锚失效会**当场断言崩溃**、后面一条都不跑；
  新装置把它报成「这条没红」并继续 —— C4 就是这个形态。
- `frontend-agent/checks/`：**110 条断言**（51+33+26）本机全绿；`npm test` 退 0。
  🆕 **2026-09-28 批 ① 后是 5 个检查 / 165 条断言**（+`taskcard_replayable_check.js` 23 条，
  +`task_trace_struct_check.js` 32 条 —— 后者是批次 B 的，本批只是把计数并进来）⇒ §9。
- `step2b` 的 M2 / M3 在改后期望下**仍红**（M2 = 4 条、M3-新 = 恰好 1 条），见 §5.1。
- 🔴 与草稿的一处出入：草稿以为「插占位组」那个 M3 在 5 组下仍只破顺序 —— **实测推翻**（§5.1），
  隔离顺序断言的变异改成了**交换两组**。

### 8.1 批 ①（2026-09-28）的实测数：**109 条变异全部命中各自点名的 red**

| 判据 | 条数 | 结果 |
|---|---|---|
| `tests/test_portal_notify.py` | 19 | 19/19 ✅（m9 拆成 m9+m9b，见 §9.3） |
| `tests/test_agent_await_event.py` | 25 | 25/25 ✅（A1~A4 + mut_await 21） |
| `tests/test_alembic_agent_task_await_migration.py` | 8 | 8/8 ✅ |
| `tests/test_alembic_user_notifications_migration.py` | 13 | 13/13 ✅ |
| `tests/test_mcp_ext_bulkhead.py` | 14 | 14/14 ✅（M4/M10 重锚） |
| `tests/test_agent_task_notice.py` | 15 | 15/15 ✅（N6/N7 重锚） |
| `tests/test_crawl_runs.py` / `test_agent_loopback.py` / `test_agent_tools.py` | 12 / 14 / 2 | ✅（mut_snapshot E*/T*/T14-15） |
| `frontend-agent/checks/taskcard_replayable_check.js` | 6 | 6/6 ✅（M6 新补，见 §9.3） |
| `frontend-agent/checks/task_trace_struct_check.js` | 9 | 9/9 ✅ |
| `frontend-agent/checks/step5_struct_check.js` | 9 | 9/9 ✅ |
| `frontend-agent/checks/step2b_struct_check.js` | 20 | 20/20 ✅（M13 锚点 / M15 red 按实测改） |

每条跑完**立即还原**，收尾 `cmp` 逐字节复校 + 复跑全绿 —— **没有一条留在工作区**
（§0 那处 `bulkhead.py` 泄漏正是「留在工作区」的代价兑现）。

**收尾总复跑**（全部 13 份宿主判据文件一次跑）：**444 passed / 0 failed**
（含 py 侧 122 条变异与 js 侧 44 条跑完之后的工作区）。
`ruff check` 对 `tests/test_agent_api.py` / `scripts/mutate.py` / `tests/test_mutate_harness.py`
⇒ **All checks passed**（🔴 收编时新写的 harness 带 5 条新债
—— 4 条 `ISC004` 隐式拼接 + 1 条 `PLW1510`，CI 的 lint 增量闸对**新增文件**基线取 0
⇒ 一并修掉才不破闸）。

⚠️ **本批含 `.py`**（`scripts/mutate.py`、`tests/*.py`、`src/octoever/crawl/routes.py` 的文案）
⇒ 按常驻纪律要问用户是否重启 :8000。
🆕 但应用**从不 import** `scripts/mutate.py`，`tests/*.py` 同理 ⇒ 严格说不影响运行中的进程；
⛔ 别照抄上一批结论，**届时现查** `lsof -t -iTCP:8000 -sTCP:LISTEN` + `ps -o lstart` 与 `.py` mtime。

⚠️ `frontend-agent/` 改了（`checks/` + `package.json`）⇒ CI 的
`git diff --exit-code src/octoever/static/agent-dist/` 闸门要求 **dist 与源码同批**。
🔴 **本批的 dist 确实变了**（未提交的批次 B「任务轨迹回放」改了 `src/`）——
**实测**（2026-09-28）：`npm run build` 重跑后产出**同一份**
`js/index.asJZ3XmX.js`（Vite 文件名带内容哈希 ⇒ 同名即同内容）· 文件集合没变 ·
`index.html` 指向的那个 hash **存在** ⇒ **dist 与源码同步**。
⚠️ 但 `git diff --exit-code agent-dist/` 是**对着 HEAD** 比的，而这两处变更（源码 + 产物）
**同批提交**才会归零 ⇒ 提交时 `agent-dist/` **必须一起进**（⛔ 别只提交源码）。
`checks/` 本身**不参与构建**（不被 `src/` 引用），但它带的 `MUTATIONS` 里那条指向
`agent-dist/index.html` 的锚点**故意不含内容哈希**（§9.3）⇒ **build 之后重跑仍命中**
（已实测：`step2b` 20/20 · `step5` 9/9 在 build 后复跑全绿）。

---

## §9 2026-09-28 批 ①：把**剩下的历史批次全部内联**（收尾）

> 本批的动机不是「整洁」，而是**还原责任**：`/tmp` 那批驱动的还原靠磁盘副本，
> 一次失败就**永久留在工作区**。真兑现过一次代价 —— `src/octoever/mcp_ext/bulkhead.py`
> 的 `if hit is None:`（`bh_mutate` 的 M7 **变异后的文本**）在工作区里躺了很久，
> 判据里那条用例一直红着，**看起来像"有人改过这行"**。⇒ 全部收进 `scripts/mutate.py` 的
> `finally` + 收尾逐字节复校。

### 9.1 py 侧：**122 条**（`scripts/mutate.py`，判据文件自带 `MUTATIONS`）

| 判据文件 | 条数 | 原驱动 |
|---|---|---|
| `tests/test_mcp_ext_bulkhead.py` | 14 | `bh_mutate.py`（🔴 M4/M10 锚点**扩写**：8 空格那行是 12 空格那行的子串） |
| `tests/test_agent_task_notice.py` | 15 | `mut_notice.py`（N6/N7 重锚；三条 red 名在 `--collect-only` 下纠正） |
| `tests/test_crawl_runs.py` | 12 | `mut_snapshot.py` E*（+ E11/E12 = 本批为 §4.2 新写的两条） |
| `tests/test_agent_loopback.py` | 14 | `mut_snapshot.py` T* |
| `tests/test_agent_tools.py` | 2 | `mut_snapshot.py` T14/T15 |
| `tests/test_agent_await_event.py` | 4 + 21 | `mut_snapshot.py` A* + `mut_await.py` 全部 |
| `tests/test_alembic_user_notifications_migration.py` | 13 | `mut_notify_mig.py` |
| `tests/test_alembic_agent_task_await_migration.py` | 8 | `mut_alembic.py` |
| `tests/test_portal_notify.py` | 19 | `mut_portal_notify.py`（18 → 19，见 9.3） |

收编时的**机械展平**（`_literal_body` 只认字面量）：路径名（`ROUTES`/`TOOLS`/`L`/`A`…）
⇒ 裸仓内相对路径串；red 由**截断前缀**（旧驱动用 `in` 匹配）⇒ 完整 node 串；
`(名字, 复合, None, red)` ⇒ `(名字, 复合, red)`（那个 `None` 是旧驱动的 `expect` 占位符）。

### 9.2 js 侧：**44 条** + 新装置 `frontend-agent/checks/mutate.js`

四个 shell/节点驱动（`step2b_mutate.sh` 20 · `step5_mutate.sh` 9 · `js_mutate_trace.sh` 9 ·
`taskcard_mutate.js` 5）全部内联进各自检查文件顶部的 `const MUTATIONS`，由
`node checks/mutate.js <检查脚本>` 跑。装置形状**与 py 侧逐条对齐**：

- 数据用 **`@babel/parser` 抠字面量切片**，⛔ **不 `require`** —— 检查是顶层脚本，
  `require` 会把断言跑一遍并 `process.exit`（对齐 py 侧「不 import 判据文件」）。
- 三种标记都认（`❌` / `🔴` / `✗`）—— 三份检查的历史标记**不统一**，⛔ 别只认前两个。
- **两道防空操作闸**：① 编辑必须真落地；② 退出码非 0 **且**输出里至少一条不符行，
  否则记「检查自己崩了」而**不是**「红了」（崩溃与「抓住」在退出码上长得一样）。
- ⛔ **不用 `/tmp` 副本**：读真文件 → 改一处 → 跑 → **立刻**还原 → 收尾逐字节复校 + 复跑全绿。
  ⇒ `js_mutate_trace.sh` 那套 `/tmp/jsmut/` 副本、以及 `step2b`/`step5` 的 argv 覆盖开关，
  本器**都不用**（`task_trace` 的 M2 因此改成**两处编辑**：删原处 + 插进轮次循环）。

### 9.3 收编时**改了**（不是纯搬运）的每一条，逐条给理由

| 改动 | 理由 |
|---|---|
| `portal_notify` 的 m9 拆成 **m9 + m9b** | m9 原叫「铃铛挪到租户切换器之后」却改的是 `v-if` ⇒ 它声明的两条 red 里，**顺序那条永远红不了**（顺序判据看下标，与门无关）。旧驱动用 `any(expect in n)` 判，**看不见**；新装置按 node 逐条判，第一次跑就报出「红了，但**红的不是这条**」。⇒ m9 只留门控那条，**新补 m9b** 真挪位置。 |
| `taskcard_replayable` 新补 **M6** | 原 5 条里**没有任何一条**能证明「⛔ 不可撤销不许出现在幂等那一支里」非空 —— M4 想打它，但 M4 先把支数打崩了（那句断言被 `branches.length === 2` 挡在外面）。M6 保住两个支、只把那句话塞进 if 支 ⇒ 单独背书它。 |
| `portal_notify` m9b M18 的 M8 / `step2b` M8 锚点**去掉内容哈希** | 原锚点写死 `index.<hash>.js` ⇒ 每次 `npm run build` 换名后锚点失效。改成「往文件名里插一段」（`js/index.` → `js/index.NOPE-`）：哈希改了照样命中。 |
| `step2b` 的 M3 由「插占位组」改成「**对调两组**」 | 期望组数是 5 时插占位组得 6 ⇒ **组数断言被同时触发**，它不再隔离顺序断言（§5.1 已记）。 |
| `mut_await` M17 的 4 元组 ⇒ 3 元组 | `(名字, 复合, None, red)` 里的 `None` 是旧驱动 `expect` 的占位符，本器认 `(名字, 复合, red)`。 |
| `step2b` M13 锚点、M15 的 red | **按实测修**：M13 原锚点写成一行，而真文件里那行是**折行的**（命中 0 次，本器报「一次都没出现」，⛔ 不是静默 no-op）；M15 的 red 原写「裸赋值」，那条**够不着**（删掉整个 `if` 后 `bare` 恒为 `null`，它只找 `IfStatement`）⇒ 先红的是「写入在守卫内」那条。 |

### 9.4 🔴 一处**与已记录结论相反**的现查（未动手，等拍板）

> 🔄 **2026-10-02 现查：这个文件已经不在了**（`ls /tmp/write_tools_mutate.py` ⇒
> No such file）。⇒ 下面这段的"成本极低的一次纯搬运"**已经不成立** —— 那 18 条现在
> 要**重写**，而且它们的判据（`tests/test_agent_tools.py` 的具体 node）得重新对一遍。
> ⚠️ 早前那句「已经丢了」在小半年后**又变成真的**了，只是这次是 `/tmp` 被清了。
> ⛔ 别再照下面这段规划工作量，🆕 但**结论方向不变**：这 18 条该不该补，仍等你拍板。

`/tmp/write_tools_mutate.py` **仍然在**（2026-09-28 现查：8457 字节，18 条，
形状恰好就是本器支持的 5 元组 `(名字, 路径, 原文, 改成, 目标 node)`，判据是
`tests/test_agent_tools.py` 的具体 node）。⇒ 早前记的「**已经丢了**」**不成立**
（`write_tools_mutate.py` 在 `/tmp`，而 §6-2 把「已丢失」当成了既定事实）。
本批**按原决定未内联它**（⛔ 不擅自扩大范围）；若要把这 18 条一并收进来，
那是一次**纯搬运**（只需把 5 个 `Path` 名字展平成相对路径串），成本极低。

### 9.5 §6-2 的现况

§6-2 那张「不内联」清单**已经基本清空**：`bh_mutate` / `mut_await` / `mut_alembic` /
`mut_notice` / `mut_snapshot` / `mut_notify_mig` / `mut_portal_notify` / `taskcard_mutate.js`
**都已内联**（见 9.1 / 9.2）。**只剩 `write_tools_mutate.py`**（9.4）。
⛔ 别把 §6-2 当成待办照抄 —— 它记的是**当时**的决定。
