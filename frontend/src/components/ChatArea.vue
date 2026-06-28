<template>
  <div class="chat-area">
    <!-- Messages -->
    <div class="msg-list" ref="msgList">
      <div v-for="(m, i) in Q.messages" :key="i">
        <div v-if="m.type === 'question'" class="chat-q" @dblclick="editMsg(i)">{{ m.text }}</div>
        <div v-else-if="m.type === 'loading'" class="chat-a"><span class="spinner" /> {{ m.text || 'AI 正在生成 SQL...' }}</div>
        <div v-else-if="m.type === 'error'" class="error-box"><strong>❌ 请求失败</strong><br />{{ m.text }}</div>
        <div v-else-if="m.type === 'chat'" class="chat-a"><div style="font-size:13px;white-space:pre-wrap">{{ m.text }}</div></div>
        <div v-else-if="m.type === 'result' && m.data" class="chat-a">
          <ResultCard :data="m.data" />
        </div>
      </div>
      <div v-if="!Q.messages.length" class="welcome">
        <h2>🧠 NL2SQL 工作台</h2>
        <p>输入自然语言，AI 自动生成 SQL 并执行查询</p>
        <div class="examples">
          <span v-for="ex in examples" :key="ex" class="ex-chip" @click="Q.question = ex; Q.doQuery()">{{ ex }}</span>
        </div>
      </div>
    </div>

    <!-- Input -->
    <div class="input-area">
      <textarea
        v-model="Q.question" @keydown="onKeydown"
        placeholder="输入自然语言查询..." rows="2"
        class="query-input" :disabled="Q.executing"
      />
      <div class="input-actions">
        <span style="font-size:10px;color:var(--text-muted)">Ctrl+Enter 执行</span>
        <button class="btn btn-primary" @click="Q.doQuery()" :disabled="Q.executing || !Q.question.trim()">
          {{ Q.executing ? '⏳' : '▶' }} 查询
        </button>
      </div>
    </div>
  </div>
</template>

<script setup>
import { nextTick } from 'vue'
import { AppStore as App } from '../stores/app-store.js'
import { QueryStore as Q } from '../stores/query-store.js'
import ResultCard from './ResultCard.vue'

const examples = [
  '查询所有用户',
  '统计各部门人数',
  '近30天订单总额按天趋势',
  '销量最高的10个商品',
]

function onKeydown(e) {
  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
    e.preventDefault()
    if (!Q.executing && Q.question.trim()) Q.doQuery()
  }
}

function editMsg(i) {
  const m = Q.messages[i]
  if (m && m.type === 'question') {
    Q.question = m.text
    nextTick(() => {
      const ta = document.querySelector('.query-input')
      if (ta) { ta.focus(); ta.select() }
    })
  }
}
</script>

<style scoped>
.chat-area { flex: 1; display: flex; flex-direction: column; min-width: 0; }
.msg-list { flex: 1; overflow-y: auto; padding: 16px; }
.chat-q { background: var(--primary-light); color: var(--primary); padding: 6px 12px; border-radius: 12px 12px 2px 12px; margin: 4px 0; display: inline-block; max-width: 80%; font-size: 13px; cursor: pointer; align-self: flex-end; }
.chat-a { margin: 8px 0; max-width: 100%; }
.error-box { padding: 10px 14px; background: var(--danger-light, #fce4e4); border: 1px solid var(--danger); border-radius: 8px; color: var(--danger); font-size: 12px; margin: 8px 0; }
.welcome { text-align: center; padding: 60px 20px; }
.welcome h2 { margin-bottom: 8px; }
.welcome p { font-size: 14px; color: var(--text-muted); }
.examples { display: flex; flex-wrap: wrap; gap: 6px; justify-content: center; margin-top: 16px; }
.ex-chip { padding: 6px 14px; border: 1px solid var(--border); border-radius: 16px; font-size: 12px; cursor: pointer; color: var(--text); transition: all 0.15s; }
.ex-chip:hover { border-color: var(--primary); color: var(--primary); background: var(--primary-light); }
.input-area { padding: 8px 16px 12px; border-top: 1px solid var(--border); background: var(--surface); }
.query-input { width: 100%; padding: 8px 12px; border: 1px solid var(--border); border-radius: 8px; font-size: 13px; font-family: var(--mono); resize: vertical; background: var(--bg); color: var(--text); outline: none; }
.query-input:focus { border-color: var(--primary); }
.input-actions { display: flex; justify-content: space-between; align-items: center; margin-top: 6px; }
</style>
