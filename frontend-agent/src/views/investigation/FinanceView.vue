<template>
  <div class="fin-view">
    <div class="fin-head">
      <div>
        <h2 class="page-title">资金链</h2>
        <p class="page-intro">
          本次研判里的资金类关系 —— 流向、过账账户与两跳链条。
          <span class="tk-dim">只看本会话最近一次运行；结果图不落库。</span>
        </p>
      </div>
      <button class="tk-btn" @click="app.activeTab = 'graph'">
        <span v-html="Icons.graph"></span> 去研判图谱
      </button>
    </div>

    <!-- 没跑过：这屏没有自己的数据源 ⇒ 空态必须给出路。
         🆕 2026-11-27（客户侧可用性批）：三档空态统一改用**共用壳** `.empty-fill`
         （圆盘图标 + 17px 结论 + 13px 解释 + 主按钮），与「任务 / 文件」两屏同形。
         原来这里是两行左对齐小灰字、连图标都没有，客户第一眼分不清"没数据"和"坏掉了"。 -->
    <div v-if="!runInfo" class="empty-fill">
      <div class="empty-ico" v-html="Icons.sync"></div>
      <div class="eh">还没有可看的资金关系</div>
      <div class="es">资金链来自最近一次研判运行 —— 先在「研判图谱」跑一次，回来这里就有。</div>
      <button class="tk-btn primary sm empty-act" @click="app.activeTab = 'graph'">去研判图谱</button>
    </div>

    <!-- 跑过但没有资金类边：与「没跑过」是两句话。 -->
    <div v-else-if="!flowEdges.length" class="empty-fill">
      <div class="empty-ico" v-html="Icons.sync"></div>
      <div class="eh">这次没有资金类关系</div>
      <div class="es">只认转账 / 消费 / 退款三类边；身份关系（共用设备、同案）不在这屏。</div>
    </div>

    <!-- 🔴 有资金边但一条金额都没有：这是「不知道金额」，⛔ 不能画成 0 元。 -->
    <div v-else-if="!moneyEdges.length" class="empty-fill">
      <div class="empty-ico" v-html="Icons.sync"></div>
      <div class="eh">这次有 {{ flowEdges.length }} 条资金关系，但没有带金额</div>
      <div class="es">
        边上的金额缺失或不是数字 —— 可能是模型没产金额列，也可能是关系本身没金额。
        ⛔ 不补 0：0 元与「不知道金额」在证据链上是相反的意思。
      </div>
    </div>

    <template v-else>
      <div class="fin-summary">
        <span class="fin-sum-q">本会话运行：{{ runInfo.question || '（未记录问题）' }}</span>
        <span>{{ moneyEdges.length }} 条带金额 / 共 {{ flowEdges.length }} 条资金关系</span>
      </div>

      <div class="fin-tiles">
        <div class="fin-tile">
          <span class="fin-tile-k">资金类关系总额</span>
          <span class="fin-tile-n">{{ fmtMoney(totalAmt) }}</span>
          <span class="fin-tile-sub">同一对实体间的累计之和</span>
        </div>
        <div class="fin-tile">
          <span class="fin-tile-k">涉及实体</span>
          <span class="fin-tile-n">{{ entityCount }}<span class="fin-tile-s">个</span></span>
          <span class="fin-tile-sub">资金边两端去重</span>
        </div>
        <div class="fin-tile">
          <span class="fin-tile-k">最大一笔关系</span>
          <span class="fin-tile-n">{{ fmtMoney(maxAmt) }}</span>
          <span class="fin-tile-sub">按来源→去向累计计</span>
        </div>
        <div class="fin-tile">
          <span class="fin-tile-k">无金额边</span>
          <span class="fin-tile-n">{{ noAmount }}<span class="fin-tile-s">条</span></span>
          <span class="fin-tile-sub">{{ noAmount ? '不参与任何求和' : '没有缺失' }}</span>
        </div>
      </div>

      <div class="fin-grid">
        <section class="fin-card">
          <div class="fin-card-hd">
            <span class="fin-card-t">资金流向 Top {{ flows.length }}</span>
            <span class="fin-card-sub">按累计金额降序</span>
          </div>
          <div v-for="f in flows" :key="f.key" class="fin-flow">
            <span class="fin-kind">{{ kindLabel(f.kind) }}</span>
            <span class="fin-flow-path">
              <span class="fin-n">{{ nodeLabel(f.from) }}</span>
              <span class="fin-arrow">→</span>
              <span class="fin-n">{{ nodeLabel(f.to) }}</span>
            </span>
            <span class="fin-flow-amt">{{ fmtMoney(f.amt) }}</span>
            <span class="fin-flow-cnt">{{ fmtCnt(f.cnt) }}</span>
          </div>
        </section>

        <section class="fin-card">
          <div class="fin-card-hd">
            <span class="fin-card-t">过账账户</span>
            <span class="fin-card-sub">既收又付（转账）；按进出合计排序</span>
          </div>
          <div v-if="!passThrough.length" class="fin-mute">
            没有既收又付的账户 —— 单边流向不构成过账。
          </div>
          <div v-for="a in passThrough" :key="a.id" class="fin-pass">
            <span class="fin-n fin-pass-n">{{ nodeLabel(a.id) }}</span>
            <span class="fin-pass-m">进 {{ fmtMoney(a.in) }}</span>
            <span class="fin-pass-m">出 {{ fmtMoney(a.out) }}</span>
            <span class="fin-pass-net" :class="a.net >= 0 ? 'is-in' : 'is-out'">
              净{{ a.net >= 0 ? '流入' : '流出' }} {{ fmtMoney(Math.abs(a.net)) }}
            </span>
          </div>
        </section>

        <section class="fin-card">
          <div class="fin-card-hd">
            <span class="fin-card-t">资金链（两跳）</span>
            <span class="fin-card-sub">A → B → C：B 既收又付；按 min(进,出) 排序</span>
          </div>
          <div v-if="!chains.length" class="fin-mute">
            没有构成两跳链条的过账账户。
          </div>
          <div v-for="c in chains" :key="c.key" class="fin-chain">
            <span class="fin-chain-path">
              <span class="fin-n">{{ nodeLabel(c.a) }}</span>
              <span class="fin-arrow">→</span>
              <span class="fin-n fin-chain-b">{{ nodeLabel(c.b) }}</span>
              <span class="fin-arrow">→</span>
              <span class="fin-n">{{ nodeLabel(c.c) }}</span>
            </span>
            <span class="fin-chain-m">进 {{ fmtMoney(c.inAmt) }} / 出 {{ fmtMoney(c.outAmt) }}</span>
          </div>
          <div class="fin-foot">min(进,出) 只是过账规模的上限估计，⛔ 不表示同一笔钱。</div>
        </section>

        <section class="fin-card">
          <div class="fin-card-hd">
            <span class="fin-card-t">口径</span>
          </div>
          <div class="fin-mute">· 金额 = 同一对「来源 → 去向」的累计（`attrs` 合并方式 `sum`），⛔ 不是单笔。</div>
          <div class="fin-mute">· 只认转账 / 消费 / 退款三类边；其他带金额的关系不并入。</div>
          <div class="fin-mute">· 缺金额（`strength` 缺失或非数值）的边只计数，⛔ 不补 0。</div>
          <div v-if="otherMoney.length" class="fin-mute">
            · 另有 {{ otherMoney.length }} 条带金额的其他关系（如冻结），未计入上述流向。
          </div>
          <div class="fin-mute">· 结果图不落库：刷新页面后要重新跑一次才有数据。</div>
        </section>
      </div>
    </template>
  </div>
</template>

<script setup>
import { computed } from 'vue'
import { useAppStore } from '../../stores/app.js'
import { Icons } from '../../components/icons.js'

const app = useAppStore()

const UNIT = '元'
// 与两个出厂领域包（公安 / 金融）的 `transfers` / `pays` / `refund` 同表。
// 🔴 只认这三类**资金流动**边；`frozen`（冻结）虽然也带金额，但不并入流向。
const FLOW_KINDS = new Set(['transfers', 'pays', 'refund'])
const KIND_LABEL = { transfers: '转账', pays: '消费', refund: '退款' }

const runInfo = computed(() => app.graphRunInfo)
const allEdges = computed(() => app.graphEdges || [])

/** 边的金额：只认 `strength.unit === '元'` 且数值有限。缺/非数值 ⇒ `null`（未知，⛔ 0）。 */
function amountOf(e) {
  const st = e && e.strength
  if (!st || st.unit !== UNIT) return null
  const n = Number(st.value)
  return Number.isFinite(n) ? n : null
}

const flowEdges = computed(() => allEdges.value.filter(e => FLOW_KINDS.has(e.kind)))
const moneyEdges = computed(() => flowEdges.value
  .map(e => ({ e, amt: amountOf(e) }))
  .filter(x => x.amt !== null))
const noAmount = computed(() => flowEdges.value.length - moneyEdges.value.length)
const otherMoney = computed(() => allEdges.value.filter(e => {
  if (FLOW_KINDS.has(e.kind)) return false
  const st = e && e.strength
  return !!st && st.unit === UNIT && Number.isFinite(Number(st.value))
}))

const totalAmt = computed(() => moneyEdges.value.reduce((a, x) => a + x.amt, 0))
const maxAmt = computed(() => moneyEdges.value.reduce((a, x) => Math.max(a, x.amt), 0))
const entityCount = computed(() => {
  const ids = new Set()
  for (const { e } of moneyEdges.value) { ids.add(e.source); ids.add(e.target) }
  return ids.size
})

const flows = computed(() => moneyEdges.value
  .map(({ e, amt }) => ({
    key: e.id, kind: e.kind, from: e.source, to: e.target, amt,
    cnt: Number((e.attrs || {}).cnt),
  }))
  .sort((a, b) => b.amt - a.amt)
  .slice(0, 12))

// 过账 / 链条只走 transfers（账户 → 账户）；消费与退款是终端支出，不构成过账。
const transfers = computed(() => moneyEdges.value.filter(x => x.e.kind === 'transfers'))

const passThrough = computed(() => {
  const m = new Map()
  const get = id => {
    if (!m.has(id)) m.set(id, { id, in: 0, out: 0 })
    return m.get(id)
  }
  for (const { e, amt } of transfers.value) {
    get(e.target).in += amt
    get(e.source).out += amt
  }
  return [...m.values()]
    .filter(a => a.in > 0 && a.out > 0)
    .map(a => ({ ...a, net: a.in - a.out, flow: a.in + a.out }))
    .sort((a, b) => b.flow - a.flow)
    .slice(0, 10)
})

const chains = computed(() => {
  const inBy = new Map()
  const outBy = new Map()
  for (const { e, amt } of transfers.value) {
    if (!outBy.has(e.source)) outBy.set(e.source, [])
    outBy.get(e.source).push({ e, amt })
    if (!inBy.has(e.target)) inBy.set(e.target, [])
    inBy.get(e.target).push({ e, amt })
  }
  const rows = []
  for (const [b, ins] of inBy) {
    const outs = outBy.get(b)
    if (!outs) continue
    const topIns = ins.slice().sort((x, y) => y.amt - x.amt).slice(0, 3)
    const topOuts = outs.slice().sort((x, y) => y.amt - x.amt).slice(0, 3)
    for (const i of topIns) {
      for (const o of topOuts) {
        if (i.e.source === o.e.target) continue   // A → B → A 是回环，不是链
        rows.push({ a: i.e.source, b, c: o.e.target, inAmt: i.amt, outAmt: o.amt,
                    amount: Math.min(i.amt, o.amt) })
      }
    }
  }
  const seen = new Set()
  return rows.sort((x, y) => y.amount - x.amount)
    .filter(r => {
      const k = r.a + '|' + r.b + '|' + r.c
      if (seen.has(k)) return false
      seen.add(k)
      return true
    })
    .slice(0, 8)
    .map(r => ({ ...r, key: r.a + '|' + r.b + '|' + r.c }))
})

function nodeLabel(id) {
  const n = (app.graphNodesById || {})[id]
  return (n && n.label) || id
}
function kindLabel(k) { return KIND_LABEL[k] || k }

function fmtMoney(n) {
  const v = Number(n)
  if (!Number.isFinite(v)) return '—'
  if (Math.abs(v) >= 1e8) return (v / 1e8).toFixed(2) + ' 亿'
  if (Math.abs(v) >= 1e4) return (v / 1e4).toFixed(1) + ' 万'
  return v.toFixed(0) + ' 元'
}
function fmtCnt(n) {
  return Number.isFinite(n) && n > 0 ? n + ' 笔' : '—'
}
</script>
