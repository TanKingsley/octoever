<template>
  <div class="wb-cfg">
    <div class="wb-cfg-head">
      <strong>Agent 配置</strong>
      <span class="wb-cfg-space">本空间</span>
      <button class="wb-cfg-fold" title="收起配置栏" @click="$emit('collapse')">
        <span v-html="Icons.chevronRight" class="wb-cfg-fold-ico"></span>
      </button>
    </div>

    <div class="wb-cfg-body">
      <!-- ══ 分组 1 · 提示词 ══════════════════════════════════════════════
           PRD 分组 1。后端**已经有**这份东西（`PromptTemplate` + `deps.py::get_aux_prompt`
           惰性种子化 `agent_default_<md5(tenant)[:6]>`），只是编辑面在管理后台。
           ⇒ 本步（施工步 1）只摆分组，读写在步 2。 -->
      <details class="cfg-grp" open>
        <summary>提示词</summary>
        <div class="cfg-in">
          <p>本空间那一份系统提示词已经存在，此刻在<strong>管理后台 → 提示词模板</strong>里编辑。</p>
          <!-- 🔴 编辑面**只回显提示词本身**：`loop.py` 每轮现拼
               `_agent_sys_prompt(tid) + _tool_catalog(specs)`，工具清单**运行时生成**、
               **不是模板的一部分**。弹窗里若把清单也回显，用户一保存就把它冻进模板 ——
               而种子提示词是客户资产（见 `docs/agent-tools-design.md`）。 -->
          <p class="cfg-miss">⛔ 待接入（步 2）：<code>/agent</code> 侧的读端点、编辑弹窗、快照 / 一键回滚。</p>
        </div>
      </details>

      <!-- ══ 分组 2 · 技能 ════════════════════════════════════════════════
           🔴 **本组的「技能」= 内置工具**（设计稿 B3），**不是**能力包。
           判据是 PRD 自己举的例子「高危技能（爬虫、写库等）」—— 那是内置工具。
           能力包走「可用能力 / 外部工具」那两屏，别往这里搬。

           🔴 **数据源是 `app.builtinCatalog`，⛔ 不是 `app.tools`。** 两者是两条口径：
           `tools` = 模型**这次能调什么**（后端装配时已把停用的滤掉），
           `builtinCatalog` = 平台**有什么、各自停没停**（**含已停用的**）。
           拿 `tools` 画的失效形态是：停用一个 ⇒ 那行从界面上**消失** ⇒
           再也没有勾回来的入口，而用户以为"平台本来就没这个工具"。
           ⇒ 后端的完整交代见 `agent/tools.py::configurable_builtins`。 -->
      <details class="cfg-grp" open>
        <summary>
          技能<span class="cfg-n">{{ enabledCount }}/{{ app.builtinCatalog.length }}</span>
        </summary>
        <div class="cfg-in">
          <p class="cfg-lead">
            模型在一次提问里<strong>能调用什么</strong>。标「高危」的会<strong>产生副作用</strong>
            （如写库、触发采集），不只是读。取消勾选 = 停用，改完自动保存。
          </p>

          <!-- 🔴 「还没拉到」与「确实一个都没有」**必须分开说**（`toolsLoaded` 就是干这个的）：
               合成一句的话，接口慢半秒时用户会读到"本空间没有技能"这句话 ——
               那是个**假的结论**，而他会据此以为功能坏了。 -->
          <div v-if="!app.toolsLoaded" class="cfg-none">正在读取技能清单…</div>
          <div v-else-if="!app.builtinCatalog.length" class="cfg-none">
            本空间还没有可配置的内置技能 —— 可能只是「数据问答」等模块未开通。
          </div>

          <!-- 🔴 勾选态读的是**`agentCfg.disabledTools`（本地乐观值）**，
               ⛔ 不是 `t.disabled`（那是目录里那份服务端快照）。用后者的话，
               点一下 → 本地改了、目录没变 ⇒ 框会**弹回原状**（看着像点不动）。
               目录只负责"有哪些、各自只读与否"，状态归 `agentCfg`。 -->
          <label v-for="t in app.builtinCatalog" :key="t.name" class="cfg-tool"
                 :class="{ off: isToolOff(t.name) }" :title="t.description">
            <input type="checkbox" :checked="!isToolOff(t.name)" @change="toggleTool(t)">
            <span class="cfg-tool-nm">{{ labelOf(t.name) }}</span>
            <code>{{ t.name }}</code>
            <!-- 🔴 判定用 `readonly`，⛔ **不是** `side_effect === 'write'` ——
                 后者对内冒工具**恒假**（内置工具没有 `side_effect` 字段，见
                 `lib/tool-labels.js` 那张表）。而 `readonly` 是**结构性**的：
                 能进这一栏的工具必然只读（后端用 `space_toggleable = bool(readonly)`
                 筛过），所以这个「普通」标**今天永远亮着**，那是如实、不是漏做 ——
                 等写工具（`tools.py` 里 "P1/P2 待接" 那批）落地，橙标会自动变亮。
                 ⛔ 别为了"让橙标出现"造一个假字段。 -->
            <span v-if="t.readonly" class="cfg-tag">普通</span>
            <span v-else class="cfg-tag hi">高危</span>
          </label>
        </div>
      </details>

      <!-- ══ 分组 3 · 知识库 ══════════════════════════════════════════════
           PRD 分组 3。**多选**已拍（B4，上限 5）。 -->
      <details class="cfg-grp" open>
        <summary>
          知识库<span v-if="app.agentCfg.kbIds.length" class="cfg-n">
            {{ app.agentCfg.kbIds.length }}/{{ app.agentCfg.kbMax }}</span>
        </summary>
        <div class="cfg-in">
          <p class="cfg-lead">
            提问时<strong>默认检索哪几个库</strong>（可多选，最多 {{ app.agentCfg.kbMax }} 个）。
            一个都不勾 = 只用标着<strong>（默认）</strong>的那个库。
          </p>

          <div v-if="!app.kbLoaded" class="cfg-none">正在读取知识库列表…</div>
          <div v-else-if="!app.kbList.length" class="cfg-none">本空间还没有知识库。</div>

          <!-- 到上限后**只禁用未勾选的**：已勾的若一起禁掉，用户就删不掉勾选了
               （而他唯一的取消手段就是取消勾选）。 -->
          <label v-for="k in app.kbList" :key="k.id" class="cfg-tool"
                 :class="{ off: !isKbOn(k.id) && atKbCap }" :title="k.id">
            <input type="checkbox" :checked="isKbOn(k.id)"
                   :disabled="!isKbOn(k.id) && atKbCap" @change="toggleKb(k.id)">
            <span class="cfg-tool-nm">{{ k.name }}</span>
            <!-- 「（默认）」紧跟库名：它**修饰这个名字**（"不勾任何框时走的就是它"），
                 所以 ⛔ 不能像标签那样 `margin-left:auto` 飘到行尾 —— 那会让它看起来
                 在修饰右边的 id。库里没勾任何框时，用户就是靠这一处知道"到底在问哪个库"。
                 判据来自服务端（`/kb/tree` 的 `default_kb_id`），前端算不出来。 -->
            <span v-if="k.isDefault" class="cfg-kb-def">（默认）</span>
            <!-- 文件夹名只在**有**的时候显示（根级库没有）—— 它的用处是分辨重名的库，
                 给每个库都补一句"（根目录）"只是噪音。 -->
            <span v-if="k.folder" class="cfg-tool-fd">{{ k.folder }}</span>
            <!-- 🔴 这个 ⚠ 长在**受影响的这一行**上 —— 那是本栏最要命的一件事
                 （勾了它，检索**一声不响地什么都不返回**），而它逐行就能判出来。
                 判据 = 生效向量模型 ≠ 系统默认，**不是**"配置里填了 embed_model"：
                 填了系统默认那个字符串的库走的是同一个集合，完全没问题。
                 位置在 id 之前：`<code>` 是行尾的机器口径，人话标注都排在它左边。 -->
            <span v-if="k.modelMismatch" class="cfg-tag inline hi">⚠ 此处检不到</span>
            <code>{{ k.id }}</code>
          </label>

          <!-- 🔴 这段**已知代价**必须留在界面上，不是只写进代码注释。
               ⚠️ 措辞**分两级、别写轻**（我第一版把最重的那条写成了"按默认走"）：
                 · `embed_model` ⇒ **整个库检不到**（chunk 在另一个集合里，不报错）
                 · 重排 / 阈值 / 检索方式 ⇒ 质量降级
               ⛔ 不写的话，这一栏看上去比单选"更强"，而它在非默认库上其实**更弱**。
               完整交代见 `utils/agent_config_store.py`。

               🆕 2026-09-24 从**两段散文**（7 行）压成**一行**：最重的那条"哪个库检不到"
               已改成**行上的 ⚠ 标**（逐行给，比一段面向所有人的散文精确），
               所以正文只需要交代**不能逐行表达**的那一半（重排/阈值降级）。
               🔴 被删掉的那句「勾选只对本空间生效 —— 服务端会核对归属」**不是**因为
               不成立了：校验还在（写侧 400 + 读侧交集，`utils/doc_store.py::owned_kb_ids`），
               而是因为**这个屏幕做不出那个动作**（列表只列本空间的库，越权 id 根本传不进来），
               所以那句话守的是一件用户在这里做不了的事。⛔ 别当成"校验被删了"再加回来。 -->
          <p class="cfg-note">
            ⚠️ 库里单独调过的<strong>重排 / 阈值 / 检索方式</strong>在这里一律按<strong>默认值</strong>走
            （标注的库更是整个检不到）。
          </p>
        </div>
      </details>

      <!-- ══ 分组 4 · 记忆设置 ════════════════════════════════════════════
           🔴 「轮数」与「持久记忆」**是两个独立维度**（B6），别画成互相依赖。 -->
      <details class="cfg-grp">
        <summary>记忆设置</summary>
        <div class="cfg-in">
          <p>
            短期记忆 = 这次对话往回带几轮，现在有一份<strong>进程级</strong>默认值、还没有按空间覆盖的机制；
            持久记忆（跨会话抽取 / 召回）是一个<strong>子系统，不是开关</strong>，本批不做，已登记为待办。
          </p>
          <p class="cfg-miss">⛔ 待接入（步 3）：轮数落 <code>Tenant.config</code>。持久记忆见待办，不画这个开关。</p>
        </div>
      </details>

      <!-- ══ 分组 5 · 环境变量 ════════════════════════════════════════════
           PRD 分组 5。**用户 2026-09-24 自己答不上"删掉它损失什么"** ⇒ 本批不做（设计稿 §4.5）。
           这一格保留只是为了让 PRD 的五个分组在界面上**数得齐**，不是待建清单。 -->
      <details class="cfg-grp">
        <summary>环境变量</summary>
        <div class="cfg-in">
          <p class="cfg-dim">
            平台侧零对应物。<strong>本批不做</strong> —— 内置工具的参数由模型填、连接串在数据源台账、
            密钥在空间配置或环境里，暂时说不出多加这一层会换来什么。
          </p>
        </div>
      </details>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted } from 'vue'
import { useAppStore } from '../stores/app.js'
import { Icons } from '../components/icons.js'
import { labelOf } from '../lib/tool-labels.js'

/* 左栏 = PRD 的「Agent 配置」，5 个分组。
 *
 * ⚠️ 施工状态：**步 1 骨架 + 步 2 技能启停 + 步 3 知识库多选**都已落地。
 * 仍然空着的是「提示词」与「记忆设置」两组 —— 它们是**诚实占位**：写明将来放什么、
 * 以及**为什么现在还没有**。那两组的 `⛔ 待接入` 红字**不动**，它们描述的事本批没做。
 *
 * 🔴 「环境变量」那组**本批不做**（B6 之外的另一条，见设计稿 §4.5）：答不上
 * "多加这一层换来什么"，保留只是为了 PRD 五个分组在界面上数得齐。
 *
 * 🔴 这里不做权限判定。左栏的写权限（B8：空间管理员及以上）在**壳**上定，
 * 同 `ChatView.showTrace` 那条注释的理由：能不能看到这一栏是**准入**问题，
 * 不该由组件内部放一个"点了会 403"的按钮来表达。
 * ✅ 壳上判的是 `App.vue::canConfigAgent`（`app.level >= 100`，即 B8 的 `admin`+），
 * **与这一栏的设计意图对齐**。
 * 🔴 后端**自己再判一次**：`PUT /agent/config` 走 `_require_admin` + 模块闸门，
 * 前端门只是不给用户看一个必然失败的东西，**不是**安的防线。
 */
const app = useAppStore()
defineEmits(['collapse'])

/* 参数（有哪些工具/库）在这里读；**状态**（各自开没开）归 `app.agentCfg`。
   两条分开的理由写在模板里那段注释上 —— 合成一条的失效形态是"点了弹回原状"。 */
onMounted(() => {
  // ⚠️ 两者都在 store 里自带守卫：`loadAgentConfig` 会放过未落库的修改，
  // `loadKbs` 只真拉一次。面板是 v-if 挂载的（收起再展开会重建），
  // 所以这里的重复调用是常态，不是异常。
  app.loadAgentConfig()
  app.loadKbs()
})

/** 目录里那份停用态**只用于兜底播种**（`bootstrap` 里），界面一律读本地乐观值。 */
const enabledCount = computed(
  () => app.builtinCatalog.filter(t => !isToolOff(t.name)).length)

const atKbCap = computed(() => app.agentCfg.kbIds.length >= app.agentCfg.kbMax)

function isToolOff(name) { return app.agentCfg.disabledTools.includes(name) }
function isKbOn(id) { return app.agentCfg.kbIds.includes(id) }

/* 🔴 `disabled_tools` 是**停用表**（列在里面 = 停用；缺键 = 全开），
   ⛔ 不是启用表 —— 写反了的表现是"勾一个反而把其它的全停了"。
   两个 toggle 都把**整表**发上去（后端是整块替换，不是增量），
   因此这里必须基于当前值算出全量。 */
function toggleTool(t) {
  const off = new Set(app.agentCfg.disabledTools)
  if (isToolOff(t.name)) off.delete(t.name)
  else off.add(t.name)
  // 排序只为让落库的值稳定（后端 `GET /config` 也回排好序的），⛔ 不是语义要求。
  app.saveAgentConfig({ disabled_tools: [...off].sort() })
}

function toggleKb(id) {
  if (!isKbOn(id) && atKbCap.value) return   // 与 `:disabled` 同一条件，防住键盘触发
  const cur = app.agentCfg.kbIds
  const next = isKbOn(id) ? cur.filter(x => x !== id) : [...cur, id]
  // ⚠️ 发送的是**勾选顺序**：后端 `_ordered_unique` 去重保序（不是 sorted），
  // 顺序对用户有意义。归属校验与上限都在服务端再判一次。
  app.saveAgentConfig({ kb_ids: next })
}
</script>
