<template>
  <div class="tools-view">
    <h2>可用能力</h2>
    <p>
      模型在一次提问里**能调用什么**，由这个空间已开通的模块决定 ——
      开通「数据问答」，它就能查业务库、检索知识库；没开通，这个列表就是空的。
    </p>

    <div v-if="!app.toolsLoaded" class="empty-fill" style="padding:40px 0;">正在读取…</div>

    <!-- 🔴 为空时**必须给出原因**（`note` 来自服务端），不能只显示「暂无数据」：
         「没开通模块」和「模型没选工具」是两回事，排障路径完全不同。 -->
    <div v-else-if="!app.tools.length" class="chat-banner warn" style="margin:0;">
      <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
      <div>
        <b>当前空间没有可作为工具的能力</b><br>
        {{ app.toolsNote || '该空间未开通「数据问答」模块。' }}
      </div>
    </div>

    <div v-for="t in app.tools" :key="t.name" class="tool-card">
      <div class="tc-head">
        <span class="tc-name">{{ t.name }}</span>
        <span class="chip" :class="t.readonly ? 'ro' : 'rw'">{{ t.readonly ? '只读' : '可写' }}</span>
      </div>
      <div class="tc-desc">{{ t.description }}</div>
    </div>

    <p v-if="app.tools.length" style="margin-top:16px;font-size:11.5px;color:var(--c-text-muted);line-height:1.9;">
      ⚠️ 这里列出的是**能力**，不是每次提问都会用到 —— 简单问题（「你好」）不会调用任何工具。
      一次提问用了哪些能力，看对话里那张过程卡。
    </p>
  </div>
</template>

<script setup>
import { useAppStore } from '../stores/app.js'
import { Icons } from '../components/icons.js'

const app = useAppStore()
</script>
