<template>
  <div class="tools-view">
    <h2>可用能力</h2>
    <p>
      模型在一次提问里<strong>能调用什么</strong>，由三样东西共同决定 ——
      这个空间已开通的模块（内置三件：查业务库 / 检索知识库）、
      平台管理员配置的<strong>外部服务</strong>（下面带 <code>mcp__</code> 前缀的那些），
      以及每个外部工具是否被逐条勾选启用、是否声明了数据出境口径。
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
        <span class="chip" :class="effect(t).cls">{{ effect(t).label }}</span>
      </div>
      <div class="tc-desc">{{ t.description }}</div>
      <!-- 🔴 只有 `write` 才有这一句：那是**对方逆着自己利益**说的唯一一句话
           （承认有副作用 = 降低被调用的概率）⇒ 值得单独提。`unknown` 零信息量，
           再刷一句只会把真提醒淹掉（与后端 `_side_effect_note` 同一口径）。 -->
      <div v-if="t.side_effect === 'write'" class="tc-warn">
        对方自己把这个工具标为非只读/破坏性 —— 调用它可能在对方系统里产生副作用。
      </div>
    </div>

    <p v-if="app.tools.length" style="margin-top:16px;font-size:11.5px;color:var(--c-text-muted);line-height:1.9;">
      ⚠️ 这里列出的是<strong>能力</strong>，不是每次提问都会用到 —— 简单问题（「你好」）不会调用任何工具。
      一次提问用了哪些能力，看对话里那张过程卡。
    </p>

    <!-- 指路：外部工具是**平台级**的（不在本模块的模块开关里），所以它的配置屏
         在侧栏单独一项、带分隔线。这里只做一次切屏，不重复那套表单。
         超管才看得到（旗标由服务端下发 —— `GET /api/v1/auth/me`，**不是**本屏调的
         `/agent/tools`：那个端点挂着模块闸，模块一关就取不到旗标了）。 -->
    <div v-if="app.toolsLoaded && app.canConfigureExternal" class="tools-config-hint">
      外部服务（<code>mcp__</code> 开头的那些）由平台统一配置 ——
      每个工具都要在那里<strong>先勾选启用、再声明数据出境口径</strong>，缺一条这里就不会出现。<br>
      <a href="#" @click.prevent="app.activeTab = 'ext'">前往左侧「外部工具」</a>
      <span style="color:var(--c-text-muted)">（各空间还要在空间管理里单独开通）</span>
    </div>
  </div>
</template>

<script setup>
import { useAppStore } from '../stores/app.js'
import { Icons } from '../components/icons.js'

const app = useAppStore()

/* 三态标签（D24）。
   🔴 **`readonly=false` 不能一律叫「可写」** —— 它把两件事压成了一句话：
   「对方明确标了可写」（逆着对方利益说的，有信息量）与
   「对方什么都没说」（零信息量）。合并显示 = 把唯一值得看的那个信号抹掉。
   `side_effect` 由服务端给（`mcp_ext/loader.py::_side_effect`）；内置工具没有它（空串），
   回落按 `readonly` 显示 —— 内置三件本来就都是只读的。 */
const SE = {
  read: { label: '只读', cls: 'ro' },
  write: { label: '对方标为可写', cls: 'rw' },
  unknown: { label: '未声明只读性', cls: 'unk' },
}
function effect(t) {
  return SE[t.side_effect] || (t.readonly ? SE.read : SE.unknown)
}
</script>
