<template>
  <!-- 🔴 这是**内部调试观测面板**（`docs/agent-cockpit-plan.md` §1.2），不是业务界面：
       它读的是 `trace`/`unfinished` 这些排障字段，措辞可以直接用工程术语。
       业务版驾驶舱要另起一份（阶段 3），**别把这个直接改造成那个** ——
       两者的读者不同（这里是排障的人，那里是业务用户），要求的安全边界也不同。

       🔴 它**不做**"反思/思考"视图。不是没做，是**没有数据源**：
       `loop.py:29-34` 明写 agent 每轮必须能返回 `tool_calls` ⇒ 只能走 langchain 的
       `astream`，而 deepseek 的 `reasoning_content` 在那条路径上被剥掉（P0 有意接受）
       ⇒ SSE 恒发 `"reasoning": ""`。所以面板上摆一个"思考"区只会永远空着，
       那比不做更糟：看的人会以为"模型没思考"。理由写在面板顶部。 -->
  <aside class="trace-panel">
    <div class="tp-head">
      <h3>执行轨迹</h3>
      <span class="tp-badge">{{ turnCount }} 轮</span>
    </div>

    <!-- 边界提示行：常驻，不是可折叠的说明。每一句都是**读这份数据时必须知道的事**，
         漏一句就会得出错误结论（尤其「截断 ≠ 脱敏」那句：
         看到一段短摘要会以为它被脱敏处理过了，其实只是被截断了）。
         措辞与 `docs/agent-cockpit-plan.md` §1.5、§1.2 的边界表**同义**，改一处要回去看那两处。 -->
    <div class="tp-note">
      <div>· 这是<strong>执行轨迹回放</strong>，不是任务规划器 —— 看到的都是<strong>已经发生的事实</strong>；无暂停/续跑。</div>
      <div>· <strong>截断 ≠ 脱敏</strong>：<code>args</code> <strong>从不脱敏</strong>（只截 160 字）；
        <code>summary</code> 截 120 字，是否脱敏取决于该能力包配没配掩码规则，未配（默认）就是原文。</div>
      <div>· 只看得到<strong>你自己的线程</strong>（服务端按租户 + 用户过滤，超管也不例外）。</div>
      <div>· <strong>没有「模型思考」</strong>：后端当前不回吐 reasoning，这一栏不存在是有意的。</div>
      <div>· <strong>严禁交付给业务操作人员查看。</strong></div>
    </div>

    <div v-if="!turns.length" class="tp-empty">
      还没有可看的轨迹 —— 问一句话，这里会显示它调了什么工具、哪一步失败了。
    </div>

    <div v-for="(t, i) in turns" :key="i" class="tp-turn">
      <!-- 最新的那一轮默认展开，历史折叠（<details> 是原生元素，零依赖、零状态） -->
      <details :open="i === turns.length - 1">
        <summary>
          <span class="tp-status" :class="t.cls">{{ t.statusText }}</span>
          <span class="tp-sum-line">
            {{ t.iters }} 轮 · {{ t.ms }} ms · 工具 {{ t.rows.length }} 次
          </span>
        </summary>

        <!-- 「未得出结论」的**原文**照摆，不在前端重新分桶：分桶口径只在服务端
             （`agent/stats.py`）有一份，这里再写一份就会两处漂移。 -->
        <div v-if="t.unfinished" class="tp-why">{{ t.unfinished }}</div>
        <div v-if="t.err" class="tp-why err">{{ t.err }}</div>

        <!-- 1. 执行时序：**按轮次分组**。"同一轮调了两个"与"两轮各调一个"
             在扁平时序上长得一样，而排障时这个区别是第一个要看的
             （哪一轮开始走偏）。`iter` 是阶段 1 才加进 trace 的 ⇒ 老数据没有它。 -->
        <div class="tp-sec">执行时序</div>
        <div v-if="!t.groups.length" class="tp-none">这一轮没有调用工具</div>
        <div v-for="g in t.groups" :key="g.key" class="tp-round">
          <div class="tp-round-head">{{ g.iter === null ? '轮次未知' : ('第 ' + (g.iter + 1) + ' 轮') }}</div>
          <div v-for="(r, j) in g.items" :key="j" class="tp-call" :class="{ fail: !r.ok }">
            <div class="tp-call-head">
              <span class="tp-dot"></span>
              <code>{{ r.tool }}</code>
              <span class="tp-ms">{{ r.ms }} ms</span>
            </div>
            <div v-if="r.args" class="tp-args">{{ r.args }}</div>
            <div v-if="r.summary" class="tp-sum">{{ r.summary }}</div>
          </div>
        </div>

        <!-- 2. 工具聚合：同一轮里哪个工具在反复失败。逐个数字都来自 trace 本身，
             不在前端另算口径（服务端 `agent/stats.py` 是跨轮的那一份）。 -->
        <div class="tp-sec">工具聚合</div>
        <div v-if="!t.agg.length" class="tp-none">—</div>
        <div v-for="a in t.agg" :key="a.tool" class="tp-agg">
          <code>{{ labelOf(a.tool) }}</code>
          <span class="tp-agg-n">{{ a.calls }} 次</span>
          <span v-if="a.fails" class="tp-agg-f">失败 {{ a.fails }}</span>
          <span class="tp-agg-n">中位 {{ a.median }} ms</span>
        </div>
      </details>
    </div>
  </aside>
</template>

<script setup>
import { computed } from 'vue'

const props = defineProps({
  // 就是 ChatView 的 `messages`（**共用同一份状态**）：实时那轮与刷新恢复那轮
  // 因此长得一模一样 —— 面板不需要自己的取数逻辑，也就不会与主界面漂移。
  messages: { type: Array, default: () => [] },
  // 工具名 → 人话（与主界面同一张表，由 ChatView 传进来，避免两份）。
  labelOf: { type: Function, default: (n) => n },
})

const turns = computed(() => props.messages
  .filter(m => m.role === 'assistant')
  .map(build))

function build(m) {
  // 结束的轮次读 `meta.trace`（有 `iter`）；进行中的轮次只有 `procs`
  // （SSE `tool_call` 的 `idx` 是 `"轮.slot"` ⇒ 轮次号从它来，别丢）。
  const trace = (m.meta && m.meta.trace) || []
  const rows = trace.length
    ? trace.map(e => ({
        tool: e.tool || '',
        ok: e.ok !== false,
        ms: e.elapsed_ms || 0,
        args: e.args || '',
        summary: e.summary || '',
        iter: (typeof e.iter === 'number') ? e.iter : null,
      }))
    : (m.procs || []).map(p => ({
        tool: p.tool || '',
        ok: p.status !== 'fail',
        ms: p.ms || 0,
        args: p.args || '',
        summary: p.summary || '',
        // `idx` 是 `"轮.slot"`；进行中的那一轮它比 trace 更即时
        iter: (() => { const n = parseInt(String(p.idx).split('.')[0], 10); return Number.isNaN(n) ? null : n })(),
      }))

  // 分组**按出现顺序**建（不排序）：`iter` 为 null 的（上线前的历史行）自成一组，
  // 摆在它实际出现的那个位置 —— 把它们全并到开头或结尾都是在编造时序。
  const groups = []
  for (const r of rows) {
    const key = r.iter === null ? '?' : String(r.iter)
    let g = groups.find(x => x.key === key)
    if (!g) { g = { key, iter: r.iter, items: [] }; groups.push(g) }
    g.items.push(r)
  }

  const byTool = new Map()
  for (const r of rows) {
    let a = byTool.get(r.tool)
    if (!a) { a = { tool: r.tool, calls: 0, fails: 0, mss: [] }; byTool.set(r.tool, a) }
    a.calls++
    if (!r.ok) a.fails++
    a.mss.push(r.ms)
  }
  const agg = [...byTool.values()].map(a => ({
    tool: a.tool, calls: a.calls, fails: a.fails,
    median: a.mss.slice().sort((x, y) => x - y)[Math.floor(a.mss.length / 2)] || 0,
  }))

  // 状态：`unfinished` 非空 = **没得出结论**（触顶/超时/模型故障/空答案四种，
  // 原文照摆 —— 分桶是服务端 `agent/stats.py` 的事，面板不重做一份口径）。
  const streaming = !!m.streaming
  const cls = m.err ? 'err' : (m.unfinished ? 'warn' : (streaming ? 'run' : 'ok'))
  const statusText = m.err ? '请求失败'
    : m.unfinished ? '未得出结论'
      : streaming ? '进行中' : '已完成'

  return {
    iters: (m.meta && m.meta.iters) || 0,
    ms: (m.meta && m.meta.total_elapsed_ms) || 0,
    rows, groups, agg, cls, statusText,
    unfinished: m.unfinished || '',
    err: m.err || '',
  }
}

const turnCount = computed(() => turns.value.length)
</script>
