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
           能力包走「可用能力 / 外部工具」那两屏，别往这里搬。 -->
      <details class="cfg-grp" open>
        <summary>技能<span class="cfg-n">{{ builtins.length }}</span></summary>
        <div class="cfg-in">
          <p class="cfg-lead">
            模型在一次提问里<strong>能调用什么</strong>。标「高危」的会<strong>产生副作用</strong>
            （如写库、触发采集），不只是读。
          </p>

          <div v-if="!builtins.length" class="cfg-none">
            本空间还没有可用的内置技能 —— 可能只是「数据问答」等模块未开通（{{ app.toolsNote || '模块未开通' }}）。
          </div>

          <label v-for="t in builtins" :key="t.name" class="cfg-tool" :title="t.description">
            <!-- 🔴 恒为选中且**禁用** —— 这不是"全都开着"的意思。
                 `GET /agent/tools` 现在只回四个字段、**不回停用态**（`routes_agent.py:181`），
                 所以这个界面**画不出真实状态**。宁可给一个点不动的框 + 一句实话，
                 也不给一个点了有用、但显示的状态是编的框。 -->
            <input type="checkbox" checked disabled>
            <span class="cfg-tool-nm">{{ labelOf(t.name) }}</span>
            <code>{{ t.name }}</code>
            <span v-if="t.side_effect === 'write'" class="cfg-tag hi">高危</span>
            <span v-else class="cfg-tag">普通</span>
          </label>

          <p class="cfg-miss">
            ⛔ 待接入（步 2）：勾选启停要等 <code>GET /agent/tools</code> 补上<strong>停用态</strong>字段；
            后端写面已经有了（<code>disabled_tools</code>，缺键=开）。
          </p>
        </div>
      </details>

      <!-- ══ 分组 3 · 知识库 ══════════════════════════════════════════════
           PRD 分组 3。**多选**已拍（B4，上限 5）。 -->
      <details class="cfg-grp">
        <summary>知识库</summary>
        <div class="cfg-in">
          <p>勾选要检索的库（可多选）。列表接口已有，勾选态要落进本空间的配置。</p>
          <p class="cfg-miss">⛔ 待接入（步 3）：多选、上限 5、并补<strong>归属校验</strong>（每个库都必须属于本空间）。</p>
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
import { computed } from 'vue'
import { useAppStore } from '../stores/app.js'
import { Icons } from '../components/icons.js'
import { labelOf, isBuiltinTool } from '../lib/tool-labels.js'

/* 左栏 = PRD 的「Agent 配置」，5 个分组。
 *
 * ⚠️ 施工状态要说清：**这是步 1（三栏骨架）**，所以下面五个分组里
 * 只有「技能」有真数据（`app.tools` 已经在 store 里、零成本），
 * 其余四组是**诚实占位** —— 写明它将来放什么、以及**为什么现在还没有**。
 *
 * 🔴 为什么不直接画满五个带输入框的分组：那五个写入面在后端**一个都不存在**
 * （`/api/v1/agent` 12 个端点零配置写面），画出来就是"点了没反应"。
 * 而且其中两条**已经定为本批不做**（B6 持久记忆是子系统、环境变量答不上必要性）——
 * 画了它们等于**告诉用户已经有这功能**。
 *
 * 🔴 这里不做权限判定。左栏的写权限（B8：空间管理员及以上）在**壳**上定，
 * 同 `ChatView.showTrace` 那条注释的理由：能不能看到这一栏是**准入**问题，
 * 不该由组件内部放一个"点了会 403"的按钮来表达。
 * ✅ 2026-09-24 那处落差已平：壳上现在判的是 `App.vue::canConfigAgent`
 * （`app.level >= 100`，即 B8 的 `admin`+），**与这一栏的设计意图对齐**。
 * ⚠️ 但**真正拦得住的是后端**：这一栏目前还全是诚实占位、没有写面，
 * 所以"前端门"眼下是**唯一的门**。步 2 接上写面时，端点必须自己再判一次角色。
 */
const app = useAppStore()
defineEmits(['collapse'])

/* 🔴 过滤用 `isBuiltinTool`（名字前缀），**不是** `side_effect`——
   理由写在那张表自己的注释里：内置工具没有 `side_effect` 字段。 */
const builtins = computed(() => app.tools.filter(isBuiltinTool))
</script>
