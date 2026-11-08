<template>
  <div class="ev-view">
    <h2 class="page-title">效果评估</h2>
    <p class="page-intro">
      拿<strong>同一批问题</strong>跑两次，把结果<strong>逐条并排</strong>放出来 ——
      回答「这次改的指令 / 换的技能，有没有把它弄坏」。
      <span class="ev-dim">评估集 → 发起回放 → 看对比。</span>
    </p>

    <!-- 🔴 这一条与「统计」那屏的横幅**方向相反**，必须显眼地说出来。
         「统计」是**全平台**口径（端点刻意不传租户，因为它算的就是跨空间的总量）；
         这一屏**跑在你当前所在的空间里** —— 回放会真的烧模型配额、按调用者身份读业务数据。
         不说的话，管理员会照着「统计」那条"全平台"的印象，以为改的是所有人。 -->
    <div class="ev-scope">
      <span v-html="Icons.shield" class="ev-scope-ico"></span>
      <div>
        <b>这一屏跑在<u>你当前所在的空间</u></b> ——
        <span class="ev-dim">与「统计」那屏的<b>全平台</b>口径<b>相反</b>：回放会真的调用模型
          （花配额）、按你的身份读业务数据。仅超管可见（服务端按超管判定）。</span>
      </div>
    </div>

    <div class="ev-layout">
      <!-- ══ 左栏：选集合 / 选回放 / 发起回放 ═══════════════════════════════ -->
      <aside class="ev-rail">
        <section class="ev-card ev-pane">
          <div class="ev-card-h">
            <span v-html="Icons.list" class="ev-h-ico"></span>
            <span>评估集</span>
            <button class="tk-btn sm ev-h-act" @click="showNewSet = !showNewSet">
              <span v-html="Icons.plus"></span> 新建
            </button>
          </div>

          <div v-if="showNewSet" class="ev-newset">
            <input class="ev-inp" v-model="newName" placeholder="集合名字（如：登录改造前）" maxlength="128">
            <input class="ev-inp" v-model="newNote" placeholder="备注（可空）" maxlength="2000">
            <button class="tk-btn primary sm" :disabled="creating" @click="createSet">
              {{ creating ? '创建中…' : '创建' }}
            </button>
            <button class="tk-btn sm" @click="showNewSet = false">取消</button>
            <div v-if="setMsg && setsState !== 'error'" class="ev-msg err" style="width:100%;margin:0;">
              {{ setMsg }}
            </div>
          </div>

          <div v-if="setsState === 'loading'" class="empty-fill mid">
            <span class="tk-spin" style="width:14px;height:14px"></span>
            <div style="margin-top:10px">正在读取评估集…</div>
          </div>
          <div v-else-if="setsState === 'error'" class="chat-banner err" style="margin:0;">
            <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
            <div><b>读取失败</b><br>{{ setMsg }}</div>
          </div>
          <div v-else-if="!sets.length" class="empty-fill">
            <div class="empty-ico" v-html="Icons.select"></div>
            <div class="eh">还没有评估集</div>
            <div class="es">先建一个，再从「历史提问」里挑几条真正难的问题放进去。</div>
            <button class="tk-btn primary sm empty-act" @click="showNewSet = true">新建评估集</button>
          </div>

          <template v-else>
            <div class="ev-row">
              <select class="ev-sel" :value="setId" @change="pickSet($event)">
                <option value="">（未选择）</option>
                <option v-for="s in sets" :key="s.id" :value="s.id">
                  {{ s.name || s.id }}{{ s.note ? ' · ' + s.note : '' }}
                </option>
              </select>
            </div>
            <div v-if="setId" class="ev-rail-meta">
              <span>
                共 {{ cases.length }} 条用例
                <span class="ev-dim">· 上限 {{ maxCases }} 条</span>
              </span>
              <button class="tk-btn sm" @click="pane = 'cases'">管理用例</button>
            </div>
            <div v-if="setId && cases.length < minCases" class="ev-warn ev-rail-note">
              低于 {{ minCases }} 条：跑出来的报告只会说「样本不足」。
            </div>
          </template>
        </section>

        <section class="ev-card ev-pane">
          <div class="ev-card-h">
            <span v-html="Icons.history" class="ev-h-ico"></span>
            <span>历次回放</span>
            <button class="tk-btn sm ev-h-act" :disabled="runsBusy" @click="loadRuns">
              <span v-html="Icons.refresh"></span> {{ runsBusy ? '读取中…' : '刷新' }}
            </button>
          </div>

          <div v-if="!setId" class="empty-fill tight">
            <div class="es">先选一个评估集。</div>
          </div>
          <!-- 🔴 三态必须分开：读取中 / 读失败 / 真的没跑过。
               原来只有"没跑过"一支 ⇒ 请求在途时、以及读取失败后
               （catch 把 `runs` 清成 `[]`）都会说"这个集合还没跑过"，
               而下面那条红色的「回放列表读取失败」同时还在 —— 两句话互相打脸。 -->
          <div v-else-if="runsBusy && !runs.length" class="empty-fill tight">
            <div class="es">正在读取回放记录…</div>
          </div>
          <div v-else-if="!runs.length && !runsMsg" class="empty-fill tight">
            <div class="es">这个集合还没跑过 —— 用下面的「开始回放」。</div>
          </div>
          <div v-else class="ev-runs">
            <div v-for="r in runs" :key="r.id" class="ev-run" :class="{ on: aId === r.id || bId === r.id }">
              <label class="ev-run-pick" :title="'勾选两次后可对比'">
                <input type="checkbox" :checked="pickedRuns.includes(r.id)" @change="pickRun(r.id)">
              </label>
              <div class="ev-run-main">
                <div class="ev-run-top">
                  <span class="ev-run-name">{{ r.label || '（未命名）' }}</span>
                  <span class="ev-tag" :class="'st-' + r.status">{{ statusText(r.status) }}</span>
                  <span v-if="aId === r.id" class="ev-side-tag">A</span>
                  <span v-if="bId === r.id" class="ev-side-tag">B</span>
                </div>
                <!-- ⚠️ `done_items` 的推进点是**每条跑完之后**（`evaluation._drive`）⇒
                     读取方别指望它实时：一条十几秒，中途那一条算不进去。 -->
                <div class="ev-run-meta">
                  {{ r.done_items }} / {{ r.total_items }}
                  <span class="ev-dim">· {{ r.created_at || '—' }}</span>
                </div>
                <div class="ev-run-act">
                  <button class="tk-btn sm" @click="loadReport(r.id)">看报告</button>
                  <!-- 🆕 2026-11-07（全局 UI 批 3）：停止是**异步写**，在途期间必须看得出来。
                       旧写法点了之后按钮还是「停止」、还能再点 —— 请求回来之前界面一字不变。 -->
                  <button v-if="r.status === 'running'" class="tk-btn danger sm"
                          :disabled="stopping === String(r.id)" @click="stopRun(r.id)">
                    {{ stopping === String(r.id) ? '停止中…' : '停止' }}
                  </button>
                  <!-- 🔴 两击删除（`arm.js`）：首击红实底 +「确认删除」，二击才真删。
                       ⚠️ `running` 时 disabled 且 title 说明原因 —— 判据与后端 409 是同一条
                       （`isRunning` / `canDelete`），⛔ 别在模板里再写一遍 `status === 'running'`。 -->
                  <button class="tk-btn danger sm" :class="armed === String(r.id) ? 'arm-on' : ''"
                          :disabled="!canDelete(r)"
                          :title="isRunning(r)
                            ? '进行中的回放不能删：先「停止」，等它结束后再删'
                            : (armed === String(r.id)
                              ? '再点一次确认：这条回放的全部条目与人评分都会被删掉'
                              : '删除这次回放（含全部条目与人评分，不可恢复）')"
                          @click="deleteRun(r)">
                    <span v-if="armed === String(r.id)" class="arm-txt">确认删除</span>
                    <span v-else v-html="Icons.trash"></span>
                  </button>
                </div>
              </div>
            </div>
          </div>

          <!-- ⚠️ 只要够两次回放就**一直**显示这一条：只在勾过之后出现的话，
               "勾两次可以对比"这件事本身就没有入口告诉用户。 -->
          <div v-if="runs.length >= 2" class="ev-cmpbar">
            <span class="ev-dim">勾选上面两行（已勾 {{ pickedRuns.length }} / 2）</span>
            <button class="tk-btn primary sm" :disabled="pickedRuns.length !== 2" @click="comparePicked">
              对比这两次
            </button>
            <button v-if="pickedRuns.length" class="tk-btn sm" @click="clearPicked">清空</button>
          </div>
          <div v-if="runsMsg" class="ev-msg err">{{ runsMsg }}</div>

          <!-- ⚠️ 中止的**粒度是一条问题**（回放不带任务行 ⇒ 跑到一半那条收不住）——
               不说的话，用户点完看到进度不动会以为"停止没生效"，然后再点几次。 -->
          <div class="ev-help">
            停止的粒度是<b>一条问题</b>：正在跑的那条会跑完才停，可能要等十几秒。
          </div>

          <div class="ev-block" style="margin-top:12px;">
            <div class="ev-block-h">发起回放</div>
            <div class="ev-row">
              <input class="ev-inp" v-model="label" maxlength="128"
                     placeholder="这一组的名字，如：改指令前 / 改指令后">
            </div>
            <div class="ev-row">
              <button class="tk-btn primary sm" :disabled="!canRun" @click="startRun">
                <span v-html="Icons.play"></span> 开始回放（{{ cases.length }} 条）
              </button>
              <button class="tk-btn sm" @click="showAdv = !showAdv">
                {{ showAdv ? '收起高级选项' : '高级选项' }}
              </button>
            </div>
            <div v-if="runMsg" class="ev-msg" :class="runOk ? 'ok' : 'err'">{{ runMsg }}</div>

            <!-- 🔴 这三个口径**落进快照**（设计稿 §4.3）。两组跑在不同脱敏口径上的话，
                 "哪边好"里就混进了一个与技能无关的变量，而报告上完全看不出来。
                 ⛔ 别把它们做成"运行时读当前设置" —— 那会让历史回放被按新配置解释。 -->
            <div v-if="showAdv" class="ev-help">
              <b>下面几项会写进这次回放的快照</b>，之后改设置<b>不会</b>影响它：
              <label class="ev-inline"><input type="checkbox" v-model="ctx.enable_masking"> 启用脱敏</label>
              <label class="ev-inline">行数上限
                <input class="ev-inp ev-inp-num" type="number" min="1" max="5000"
                       v-model.number="ctx.max_rows" placeholder="默认">
              </label>
              <br>v1 每个问题<b>只跑一次</b>；同一套配置跑两次结果本来就会不同 ——
              这是模型随机性，所以对照表里<b>不做平均</b>。
            </div>
          </div>
        </section>
      </aside>

      <!-- ══ 右栏：结果区（改动 / 用例 / 报告 / 对比）═════════════════════ -->
      <main class="ev-main">
        <div class="ev-tabs">
          <button class="ev-tab" :class="{ active: pane === 'changes' }" @click="pane = 'changes'">最近改动</button>
          <button class="ev-tab" :class="{ active: pane === 'cases' }" @click="pane = 'cases'">用例</button>
          <button class="ev-tab" :class="{ active: pane === 'report' }" @click="pane = 'report'">单组报告</button>
          <!-- ⚠️ 页签**永远可点**：`disabled` 会把"还没选回放"这个可操作的状态
               表现成"按钮坏了"。进去之后由副标题与那一键入口告诉人该做什么。 -->
          <button class="ev-tab" :class="{ active: pane === 'compare' }"
                  @click="pane = 'compare'">逐条对比</button>
        </div>

        <div v-if="!setId" class="ev-card ev-res-prompt">
          <div class="empty-fill">
            <div class="empty-ico" v-html="Icons.select"></div>
            <div class="eh">先建或选一个评估集</div>
            <div class="es">评估集就是「这一批问题」—— 建好之后，同一批问题才能在改动前后各跑一次。</div>
            <button class="tk-btn primary sm empty-act" @click="showNewSet = true">新建评估集</button>
          </div>
        </div>

        <!-- ══ 改动前后（时间线）══════════════════════════════════════════ -->
        <section v-show="setId && pane === 'changes'" class="ev-card ev-res">
          <div class="ev-card-h">
            <span v-html="Icons.history" class="ev-h-ico"></span>
            <span>最近改动</span>
          </div>

          <div v-if="pendingChange" class="ev-pending">
            <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;"></span>
            <span><b>最近一次改动之后还没有跑过回放</b>
              <span class="ev-dim">（{{ pendingChange.created_at || '时间未知' }}）</span></span>
            <button class="tk-btn sm" :disabled="!canRun" @click="startRun">发起回放</button>
          </div>

          <div v-if="!tlMerged.length" class="empty-fill tight">
            <div class="es">这个集合还没有回放或配置变更。跑一次之后，这里会按时间列出「每一次的配置事实」。</div>
          </div>

          <!-- 🆕 ══ 改动前后（时间线）═══════════════════════════════════════════
               设计稿 §4.2 的界面主件。"这两次并排"（对比）只回答了「有什么不一样」，
               回答不了「**这两次之间发生了什么**」—— 而后者才是"改完之后到底变好没有"
               能被读出来的前提。每一段标出**当时**的那三样事实。
               🔴 **顺序是服务端给的**（`timeline` 升序，与回放列表**刻意相反**）⇒
               ⛔ 这里不许再 `reverse()` 一遍：那就多出一份"谁负责顺序"的实现。 -->
          <div class="ev-tl" v-if="tlMerged.length">
            <div class="ev-block-h" style="margin-top:14px;">改动前后（从左到右＝从早到晚）</div>
            <div class="ev-help" style="margin-top:0;">
              每一段是<b>当时</b>的事实（技能正文版本 + 当时的勾选）。带<b>「改」</b>字的是
              <b>配置变更</b>，补在尾端：<b>改了还没跑回放</b>的那一次。
              <b>本屏不算「改前改后差多少」</b>，<b>「哪边好」由人看</b>。
            </div>
            <!-- 🆕 默认只看尾部：全部铺开会把页面拉成一长条"历史档案"。
                 窗口从**倒数第二次回放**开始（保证至少有一组完整的前后）。
                 ⚠️ 收起的段用 `v-show`，⛔ 不是 `v-if` —— 文字仍在 DOM 里，
                 渲染烟测的段序/计数判据不会因为"默认收起"而变成测空气。 -->
            <div v-if="tlWindowStart" class="ev-tl-more">
              <button class="tk-btn sm" @click="showAll = !showAll">
                {{ showAll ? '只显示最近两轮' : `显示更早的 ${tlWindowStart} 段` }}
              </button>
              <span class="ev-dim">默认从倒数第二次回放开始。</span>
            </div>
            <div class="ev-tl-line">
              <div v-for="(t, idx) in tlMerged" :key="t._k + ':' + t.id" class="ev-tl-seg"
                   v-show="showAll || idx >= tlWindowStart">
                <!-- ══ 一次回放 ══ -->
                <div v-if="t._k === 'run'" class="ev-tl-run">
                  <div class="ev-tl-h">
                    <span class="ev-tl-i">{{ t._i + 1 }}</span>
                    <span class="ev-tl-n">{{ t.label || '（未命名）' }}</span>
                    <span class="ev-tag" :class="'st-' + t.status">{{ statusText(t.status) }}</span>
                  </div>
                  <div class="ev-dim ev-tl-t">{{ t.created_at || '—' }}</div>
                  <TlRow name="正文" :fact="tlVersions(t)" />
                  <TlRow name="勾了技能" :fact="tlPicked(t.enabled_uploaded)" />
                  <TlRow name="勾了方案" :fact="tlPicked(t.enabled_scenarios)" />
                  <TlRow name="流程" :fact="tlFlow(t.enabled_flow)" />
                  <!-- ⚠️ 拿没跑完的一次去对比是**允许**的（那是它自己的用途之一），
                       但必须说出来：配对表里那几条会显示「没有结果」，看着像"模型没答"，
                       实际是"还没跑到"。 -->
                  <div v-if="t.status !== 'done'" class="ev-warn ev-tl-note">
                    这一次还没跑完（{{ t.done_items }} / {{ t.total_items }}）—— 拿它去对比，
                    没跑到的那几条在配对表里会显示「没有结果」。
                  </div>
                  <!-- 🔴 上一条**回放**（⛔ 不是"左边那一格"）：中间夹了变更行时，
                       按格子取邻居会拿一条变更去对比 ⇒ 拿到 undefined 的 id。 -->
                  <button v-if="t._i" class="tk-btn sm ev-tl-act"
                          @click="comparePair(timeline[t._i - 1].id, t.id)">
                    与上一条对比（{{ t._i }} → {{ t._i + 1 }}）
                  </button>
                </div>

                <!-- ══ 一次配置变更（批 14b）—— 时间线的**尾端** ══
                     🔴 它**不是一次回放**：没有状态、没有进度、也没有结果可比。
                     ⛔ 别给它画上面那个对比按钮 —— 那个按钮要的是一个 eval run id。 -->
                <div v-else class="ev-tl-chg">
                  <div class="ev-tl-h">
                    <span class="ev-tl-i ev-tl-i-chg">改</span>
                    <span class="ev-tl-n">{{ chKind(t.kind) }}</span>
                  </div>
                  <div class="ev-dim ev-tl-t">{{ t.created_at || '—' }}</div>
                  <TlRow :name="chName(t)" :fact="chArrow(t)" />
                </div>
              </div>
            </div>
          </div>
        </section>

        <!-- ══ 用例 ═══════════════════════════════════════════════════════ -->
        <section v-show="setId && pane === 'cases'" class="ev-card ev-res">
          <div class="ev-card-h">
            <span v-html="Icons.list" class="ev-h-ico"></span>
            <span>用例</span>
            <span class="ev-dim ev-h-sub" v-if="cases.length">
              共 {{ cases.length }} 条 · 上限 {{ maxCases }} 条
            </span>
            <button class="tk-btn sm ev-h-act" :disabled="!setId" @click="startAddFromHistory">
              <span v-html="Icons.history"></span> 从历史提问里挑
            </button>
          </div>

          <div v-if="historyNote && showHist" class="ev-note">{{ historyNote }}</div>

          <div v-if="pickState === 'loading' && showHist" class="empty-fill tight">
            <span class="tk-spin" style="width:13px;height:13px"></span>
            <div style="margin-top:8px">正在读历史提问…</div>
          </div>
          <div v-else-if="pickState === 'error' && showHist" class="chat-banner err" style="margin:0 0 10px;">
            <div><b>历史提问读取失败</b><br>{{ histMsg }}</div>
          </div>

          <div v-else-if="showHist && history.length" class="ev-pick">
            <div class="ev-pick-h">
              <span>勾上加入本集合</span>
              <input class="ev-inp ev-hist-q" v-model="histQuery" placeholder="搜问题…">
              <label class="ev-inline">
                <input type="checkbox" v-model="histOnlyUnfinished"> 只看当初没做完的
              </label>
              <button class="tk-btn sm" :disabled="!pickedHist.length || adding" @click="addPicked">
                加入选中（{{ pickedHist.length }}）
              </button>
            </div>
            <label v-for="(h, i) in histFiltered" :key="i" class="ev-pick-row">
              <input type="checkbox" :value="h.question" v-model="pickedHist">
              <span class="ev-pick-q">{{ h.question }}</span>
              <!-- ⚠️ 空串 = 那次答完了。⛔ 别回落到"正常"两个字：那是在替模型背书。 -->
              <span v-if="h.unfinished" class="ev-bad-tag" :title="h.unfinished">当初没做完</span>
              <span class="ev-dim ev-pick-t">{{ h.asked_at }}</span>
            </label>
            <div v-if="!histFiltered.length" class="ev-note" style="margin:6px 0 0;">
              没有符合条件的问题。
            </div>
          </div>

          <div class="ev-row" v-if="setId">
            <textarea class="ev-ta" v-model="manual" rows="3"
                      placeholder="也可以直接录入：一行一条问题"></textarea>
            <button class="tk-btn sm" :disabled="!manual.trim() || adding" @click="addManual">
              加入（{{ manualLines }} 条）
            </button>
          </div>
          <div v-if="caseMsg && caseState !== 'error'" class="ev-msg err">{{ caseMsg }}</div>

          <!-- 🔴 三态：**别让「还没读到」渲染成「这个集合是空的」** —— 本仓反复吃过的形状。
               一个假空态会让人以为"用例丢了"，然后再录一遍（上限就是在这时候被撑破的）。 -->
          <div v-if="caseState === 'loading'" class="empty-fill tight">
            <span class="tk-spin" style="width:13px;height:13px"></span>
            <div style="margin-top:8px">正在读用例…</div>
          </div>
          <div v-else-if="caseState === 'error'" class="chat-banner err" style="margin:0;">
            <div><b>用例读取失败</b><br>{{ caseMsg }}</div>
          </div>
          <table v-else-if="cases.length" class="ev-table">
            <thead><tr>
              <th style="width:52px">#</th><th>问题</th>
            </tr></thead>
            <tbody>
              <tr v-for="c in cases" :key="c.id">
                <td class="ev-c">{{ c.seq }}</td>
                <td class="ev-q">{{ c.question }}</td>
              </tr>
            </tbody>
          </table>
          <div v-else-if="setId" class="empty-fill tight">
            <div class="es">这个集合还没有用例 —— 上面「从历史提问里挑」或直接录入。</div>
          </div>
        </section>

        <!-- ══ 单组报告 ═══════════════════════════════════════════════════ -->
        <section v-show="setId && pane === 'report'" class="ev-card ev-res">
          <div class="ev-card-h">
            <span v-html="Icons.doc" class="ev-h-ico"></span>
            <span>单组报告<template v-if="report"> —— {{ report.run.label || report.run.id }}</template></span>
            <span class="ev-dim ev-h-sub" v-if="report">
              这次回放用的轮次上限 {{ report.max_iters == null ? '未知' : report.max_iters }}
            </span>
          </div>

          <div v-if="reportState === 'loading'" class="empty-fill mid">
            <span class="tk-spin" style="width:14px;height:14px"></span>
            <div style="margin-top:10px">正在读取报告…</div>
          </div>
          <div v-else-if="reportState === 'error'" class="chat-banner err" style="margin:0;">
            <div><b>报告读取失败</b><br>{{ reportMsg }}</div>
          </div>
          <div v-else-if="!report" class="empty-fill tight">
            <div class="es">在左边点某一次回放的「看报告」。</div>
          </div>

          <div class="ev-block" v-else>
            <!-- 🔴 服务端这份报告里**没有 `summary`** ⇒ 下面的数字全是空的。
                 塌成一句"样本不足"就等于把**形状对不上**说成了**跑得少** ——
                 两者要采取的处置完全相反（一个去修接口，一个去加用例）。 -->
            <div v-if="!report.summary" class="chat-banner err" style="margin:0 0 12px;">
              <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
              <div><b>这份报告没有带摘要</b> —— 下面的数字全是空的，<b>别当成 0 读</b>。
                这是接口形状对不上（服务端该回 <code>summary</code>），不是"这次跑得少"。</div>
            </div>
            <div class="ev-block-h">成效分桶</div>
            <!-- 🔴 分母是 `judged`（排除「判不了」），⛔ 不是 `total`。
                 "判不了"是**不知道**，不是**做得不好** —— 并进分母等于把平台故障算成模型不行。 -->
            <div class="ev-kv">
              <span>跑完可判 <b>{{ repS.judged }}</b> 条</span>
              <span class="ev-dim">共 {{ repS.total }} 条</span>
              <!-- ⚠️ 判不了**必须单独一档**摆出来，⛔ 不许并进任何一桶。 -->
              <span v-if="repS.unknown" class="ev-warn">判不了 <b>{{ repS.unknown }}</b> 条（已排除出分母）</span>
            </div>
            <!-- 🔴 样本不足时**只显示这句话、不给任何比率**（设计稿 §5.5）：
                 5 条以下的百分比是假精度，而它看起来比"样本不足"权威得多。 -->
            <div v-if="!repS.enough" class="chat-banner warn" style="margin:10px 0 0;">
              <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
              <div><b>样本不足</b> —— 可判的只有 {{ repS.judged }} 条（少于 {{ report.min_cases }} 条）。
                这里<b>不给比例</b>：小样本上的百分比是假精度，看起来却比「样本不足」权威得多。
                把评估集的用例加多几条再跑。</div>
            </div>
            <div v-else class="ev-rows">
              <div v-for="(n, k) in repS.buckets" :key="k" class="ev-rrow">
                <span class="ev-rk">{{ bucketLabel(k) }}</span>
                <span class="ev-rv">{{ n }}</span>
              </div>
            </div>

            <!-- 🆕 人工评分：可选、只计数。⚠️ 覆盖度必须与三档一起显示 ——
                 只报「好 2 · 一般 1」会让 3 条已评看起来像评了全部。 -->
            <div class="ev-block-h" style="margin-top:14px;">人工评分（可选）</div>
            <template v-if="repS.human">
              <div class="ev-kv">
                <span>已评 <b>{{ repS.human.rated }}</b> / {{ repS.total }} 条</span>
                <span>好 <b>{{ repS.human.good }}</b></span>
                <span>一般 <b>{{ repS.human.fair }}</b></span>
                <span>差 <b>{{ repS.human.bad }}</b></span>
                <span v-if="repS.human.unrated" class="ev-dim">
                  还没评 {{ repS.human.unrated }} 条
                </span>
              </div>
              <div class="ev-help">
                评分是<b>人的判断</b>，在「逐条对比」里逐条打；这里只做计数，
                <b>不折算成分数，也不产出胜负</b>。评分是可选的。
              </div>
            </template>
            <div v-else class="ev-help">
              这份报告没有带人工评分计数（服务端版本较旧）。
            </div>

            <!-- 🔴 「文案为主 + 数值并列」的落点：两边的判定不一致的，**正是要让人看见的东西**
                 —— 数值触顶但文案不是触顶 ⇒ 那条其实是**模型故障**被数值口径误记成了"轮次不够"。 -->
            <div class="ev-block-h" style="margin-top:14px;">交叉校验（数值侧）</div>
            <div class="ev-rows">
              <div v-for="(n, k) in repS.cross_check" :key="k" class="ev-rrow">
                <span class="ev-rk">轮次跑到上限、成效是「{{ bucketLabel(k) }}」</span>
                <span class="ev-rv">{{ n }}</span>
              </div>
              <div v-if="!Object.keys(repS.cross_check || {}).length" class="ev-rrow">
                <span class="ev-rk ev-dim">没有一条跑到轮次上限</span>
              </div>
            </div>
            <div class="ev-help">
              判据是<strong>轮次里那句原文</strong>，不是数值推导 —— 触顶与「最后一轮模型调用失败」
              都可能让轮次等于上限。两边对不上时，<b>以文案为准</b>。
            </div>

            <!-- ⚠️ 三态：`denied_unknown > 0` = 有行**没采到**这一列 ⇒ 一句话都没有就等于
                 默认"没有工具被拒"，而"有没有工具需要人工确认"正是这一屏的存在理由。 -->
            <div class="ev-block-h" style="margin-top:14px;">回放中被人为拦下的工具</div>
            <div v-if="repS.denied_unknown" class="ev-warn ev-help" style="margin:0;">
              有 <b>{{ repS.denied_unknown }}</b> 条<b>没采到</b>这个信息 ——
              下面的名单只覆盖采到的那些，<b>不等于"没有工具被拒"</b>。
            </div>
            <div class="ev-help">
              <template v-if="(repS.denied_tools || []).length">
                被拦下：<code v-for="t in repS.denied_tools" :key="t" class="ev-code">{{ t }}</code>
                <br>回放时<b>没有人在旁边点头</b>，所以需要人工确认的工具一律判「拒绝」并如实记下来
                —— ⛔ 不是静默跳过（那会让两次回放的样本不可比而不自知）。
              </template>
              <template v-else>这一次没有任何工具被拦下。</template>
            </div>
          </div>
        </section>

        <!-- ══ 逐条对比 ═══════════════════════════════════════════════════ -->
        <section v-show="setId && pane === 'compare'" class="ev-card ev-res">
          <div class="ev-card-h">
            <!-- ⚠️ 这一格**刻意不带图标**：本仓 icons.js 的契约是「一键一义」，
                 而"两样东西并排"这个概念现在**没有**对应的图标 —— 借 `copy`（复制）
                 或 `nodes`（外部工具）的形都会让那两个图标从此两义。⛔ 别为了整齐硬挑一个。 -->
            <span>逐条对比</span>
            <button class="tk-btn sm ev-h-act" :disabled="cmpState === 'loading'" @click="loadCompare">
              <span v-html="Icons.refresh"></span> 重新对比
            </button>
          </div>

          <div v-if="!aId || !bId" class="empty-fill tight">
            <div class="eh">还没有选好两次回放</div>
            <div class="es">在左边勾选两行，再点「对比这两次」；或在「最近改动」里点「与上一条对比」。</div>
            <button v-if="runs.length >= 2" class="tk-btn primary sm" style="margin-top:12px;"
                    @click="compareLatest">用最近两次回放对比</button>
            <div v-else class="es" style="margin-top:6px;">这个集合还不够两次回放。</div>
          </div>
          <div v-else>
            <div class="ev-dim" style="font-size:12px;margin-bottom:10px;">
              A = <b>{{ runName(aId) }}</b> ｜ B = <b>{{ runName(bId) }}</b>
            </div>
            <!-- ⚠️ 评分失败提示归**调用点**（`api()` 一字不弹）——
                 放在这里而不是顶栏，是因为它只跟「逐条对比」这一屏有关。 -->
            <div v-if="rateMsg" class="ev-note ev-warn" style="margin:0 0 10px;">{{ rateMsg }}</div>

            <div v-if="cmpState === 'loading'" class="empty-fill mid">
              <span class="tk-spin" style="width:14px;height:14px"></span>
              <div style="margin-top:10px">正在配对…</div>
            </div>
            <div v-else-if="cmpState === 'error'" class="chat-banner err" style="margin:0;">
              <div><b>对比失败</b><br>{{ cmpMsg }}</div>
            </div>

            <template v-else-if="cmp">
              <!-- ⚠️ 两组预算不同 ⇒ 两侧的「跑到上限」是两个不同的数，
                   数值列**不可直接比**。⛔ 不拦（对比配置正是本功能的用途之一），只说出来。 -->
              <div v-if="cmp.budgets_differ" class="chat-banner warn" style="margin:0 0 12px;">
                <span v-html="Icons.alert" style="width:15px;height:15px;flex-shrink:0;margin-top:1px;"></span>
                <div><b>两组的轮次上限不同</b>（A = {{ cmp.a.max_iters }}，B = {{ cmp.b.max_iters }}）
                  —— 下面的「跑到上限」是两个不同的数，<b>不可直接比</b>。</div>
              </div>

              <div class="ev-cmp2">
                <div class="ev-cmp-col">
                  <div class="ev-cmp-h">A · {{ cmp.a.label || cmp.a.id }}</div>
                  <div class="ev-cmp-body">{{ summaryLine(cmp.summary_a) }}</div>
                </div>
                <div class="ev-cmp-col">
                  <div class="ev-cmp-h">B · {{ cmp.b.label || cmp.b.id }}</div>
                  <div class="ev-cmp-body">{{ summaryLine(cmp.summary_b) }}</div>
                </div>
              </div>
              <!-- 🔴 两组各自是否够样本，**分开判** —— 拿一边的样本量去替另一边背书是错的。 -->
              <div v-if="!cmp.summary_a.enough || !cmp.summary_b.enough" class="ev-help">
                ⚠️ 样本不足的那一组（少于 {{ cmp.min_cases }} 条可判）<b>不给比例</b>，
                上面只列绝对条数。
              </div>

              <!-- 🔴 这些是**描述性计数**，不是结论：数的是"两边的判定一样不一样"，
                   ⛔ 不是"哪边更好"（设计稿 §5.4）。 -->
              <div class="ev-kv" style="margin:12px 0 10px;">
                <span>共 <b>{{ cmpCounts.total }}</b> 条配对</span>
                <span :class="{ 'ev-warn': cmpCounts.diff }">结果不同 <b>{{ cmpCounts.diff }}</b> 条</span>
                <span v-if="cmpCounts.miss" class="ev-warn">一侧没跑到 <b>{{ cmpCounts.miss }}</b> 条</span>
                <span>B 非「正常答完」 <b>{{ cmpCounts.bBad }}</b> 条</span>
              </div>
              <div class="ev-filter">
                <button class="ev-tab" :class="{ active: cmpFilter === 'all' }"
                        @click="cmpFilter = 'all'">全部 {{ cmpCounts.total }}</button>
                <button class="ev-tab" :class="{ active: cmpFilter === 'diff' }"
                        @click="cmpFilter = 'diff'">只看不同 {{ cmpCounts.diff + cmpCounts.miss }}</button>
                <button class="ev-tab" :class="{ active: cmpFilter === 'b_bad' }"
                        @click="cmpFilter = 'b_bad'">只看 B 非正常 {{ cmpCounts.bBad }}</button>
              </div>

              <div class="tk-scroll-x">
                <table class="ev-table ev-cmp-table">
                  <thead><tr>
                    <th style="width:36px">#</th>
                    <th>问题</th>
                    <th style="width:23%">A</th>
                    <th style="width:23%">B</th>
                  </tr></thead>
                  <tbody>
                    <tr v-for="p in cmpPairs" :key="p.case_id + ':' + p.repeat_idx">
                      <td class="ev-c">{{ p.seq }}</td>
                      <td class="ev-q">
                        <div>{{ p.question }}</div>
                        <div class="ev-diff" :class="'k-' + diffTag(p).k">{{ diffTag(p).t }}</div>
                      </td>
                      <td><SideCell :side="p.a" /></td>
                      <td><SideCell :side="p.b" /></td>
                    </tr>
                  </tbody>
                </table>
              </div>
              <div v-if="!cmpPairs.length" class="ev-note" style="margin-top:10px;">
                当前筛选下没有条目。
              </div>
              <div class="ev-help">
                一行 = <b>同一条问题</b>在两侧的结果（同一句对同一句，这样问题难度的差异就被消掉了）。
                <b>一侧没跑到的照样留一行</b>（显示「没有结果」）—— 跳过会让"某一组少跑了几条"
                从表上整片消失，而样本量恰恰是这份对照最需要说清楚的事。
              </div>
            </template>
          </div>
        </section>
      </main>
    </div>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted, onUnmounted, h } from 'vue'
import { useAppStore } from '../stores/app.js'
import { Icons } from '../components/icons.js'
import { useArmConfirm } from '../lib/arm.js'

const app = useAppStore()

/*: 分桶的**显示名**。键名逐字抄服务端 `agent/stats.py::_REASON_BUCKETS` ——
   前端不自己定义桶，只把服务端的桶翻译成人话（与 `AgentStatsView` 同一份表，
   多了一个 `completed`：那是「正常答完」，不是失败桶）。 */
const BUCKET_LABELS = {
  completed: '正常答完',
  llm_error: '模型调用失败',
  iters_exhausted: '达到轮次上限',
  timeout: '处理超时',
  empty_answer: '模型没有返回内容',
  await_unknown: '等待的采集没有结果',
  await_unread: '采集跑完了但内容没读出来',
  other: '未归类（分桶表没跟上）',
}

const STATUS_TEXT = {
  running: '进行中', done: '已完成', cancelled: '已中止', failed: '失败了',
}

const sets = ref([])
const setId = ref('')
const cases = ref([])
const maxCases = ref(0)
const minCases = ref(5)
const runs = ref([])
/*: 两击删除（`src/lib/arm.js`，同扩展工具屏 / 上传技能屏）。🔴 键统一 `String(r.id)`，
   模板与 `deleteRun` **必须逐字同形**（`press()` 按 `===` 比）。 */
const { armed, press } = useArmConfirm()
/*: 正在删的那一条（请求在途时禁掉按钮，⛔ 不给连点留第二次机会）。 */
const deleting = ref('')
/* 🆕 2026-11-07（全局 UI 批 3）：正在请求停止的那一条（存 id 串，`''` = 没有）。
   与 `deleting` 同形但**不共用**：删与停可以指向两条不同的回放。 */
const stopping = ref('')
/*: 🆕 同一评估集的历次回放，**升序**（老的在前）+ 每一段当时的事实（批 14 §4.2）。
   🔴 它与上面那个 `runs` **同源但方向相反**，⛔ 不是重复：`runs` 是"挑两次来对比"
   （最近的在最前），这一条是给人**从左往右读**的。顺序由服务端给（`runs_timeline`），
   ⛔ 前端不许自己 `reverse()`。 */
const timeline = ref([])
/*: 🆕 批 14b：本空间**相关**的配置变更，**升序**。
   🔴 "相关" 包含**平台级**那几条（上传 / 卸载技能），它们不属于任何空间，
   但确实改变了这个空间的回放条件 —— 过滤在服务端 `list_changes` 里做，
   ⛔ 前端别自己再筛一遍 `tenant_id`（筛掉之后**没有任何红灯**，
   表现只是"时间线短了一截"，与"确实没改过"长得一模一样）。 */
const changes = ref([])
const history = ref([])
const historyNote = ref('')
const pickedHist = ref([])
const histQuery = ref('')
const histOnlyUnfinished = ref(false)
const showHist = ref(false)

const setsState = ref('loading')   // 评估集清单的三态
const caseState = ref('idle')      // 用例表的三态
const pickState = ref('idle')      // 历史提问的三态
const reportState = ref('idle')    // 单组报告的三态
const cmpState = ref('idle')       // 对比的三态

/*: ⚠️ 提示**按区域分开**。原先一个 `msg` 被所有操作复用 ⇒ 在 A 卡片里点失败，
    错误可能显示在 B 卡片里；现在每张卡只说自己的事。 */
const setMsg = ref('')
const caseMsg = ref('')
const histMsg = ref('')
const runsMsg = ref('')
/* 🔴 读取进行中（只给"非静默"刷新打标：轮询失败时不能把屏幕闪成空态）。
   计数而不是布尔 —— 切集合时两次请求会并发，先回来的那次不能提前关掉。 */
const runsBusy = ref(false)
let _runsInflight = 0
const reportMsg = ref('')
const cmpMsg = ref('')
const runMsg = ref('')
const runOk = ref(false)

/*: 🆕 人工评分（§5.4「哪边好由人看」）。三档**等距**，⛔ 不换算成分数 ——
    一旦加权求和，"人评"就变成平台算出来的结论，而那正是这一屏刻意不产出的东西。 */
const RATING_OPTS = [
  { v: 'good', t: '好' },
  { v: 'fair', t: '一般' },
  { v: 'bad', t: '差' },
]
const rateBusy = reactive({})   // item_id → true（逐格防连点）
const rateMsg = ref('')

const showNewSet = ref(false)
const showAdv = ref(false)
const showAll = ref(false)
const newName = ref('')
const newNote = ref('')
const creating = ref(false)
const adding = ref(false)
const manual = ref('')

const label = ref('')
/* 🔴 三个口径**进快照**（设计稿 §4.3）—— `as_of` v1 不给输入框（留空），
   ⛔ 但**必须**照样提交：不提交的话服务端拿到的是 `None`，与界面上显示的
   "不回溯"是同义，而那正是我们要的。 */
const ctx = reactive({ enable_masking: false, max_rows: null })

const report = ref(null)
const aId = ref('')
const bId = ref('')
const pickedRuns = ref([])
const cmp = ref(null)
const cmpFilter = ref('all')
/*: 右栏当前显示哪一块：`changes` / `cases` / `report` / `compare`。
    🔴 结果区用 `v-show` 而不是 `v-if` —— 渲染烟测要一次看到四块（它只 SSR 一遍），
    而用户同一时刻只看一块。 */
const pane = ref('changes')

/*: 报告卡里那个摘要对象（服务端 `eval_report.summarize()` 的返回值）。
   🔴 **必须是个真 binding**：模板里写裸的 `s.judged` 会被编成 `_ctx.s.judged`，
   而 `_ctx.s` 是 `undefined` ⇒ 一渲染这张卡就 `TypeError` ⇒ **整屏白掉**
   （2026-10-02 那次"左栏整块空白"是同一类：静态检查全绿、build 全绿、只有真渲染才炸）。
   ⚠️ 服务端没带 `summary` 时回 `{}` 而⛔ 不是 `null`：`null` 会让上面那句话**再犯一次**。
   缺摘要这件事由模板里那条红字横幅负责说出口（⛔ 不静默当成"样本不足 0 条"）。 */
const repS = computed(() => (report.value && report.value.summary) || {})

const manualLines = computed(() =>
  manual.value.split('\n').map(x => x.trim()).filter(Boolean).length)
const canRun = computed(() =>
  !!setId.value && cases.value.length > 0 && !runMsg.value.startsWith('正在'))

const histFiltered = computed(() => {
  const q = histQuery.value.trim().toLowerCase()
  return history.value.filter(h => {
    if (histOnlyUnfinished.value && !h.unfinished) return false
    return !q || String(h.question || '').toLowerCase().includes(q)
  })
})

function bucketLabel(k) { return BUCKET_LABELS[k] || k }
function statusText(s) { return STATUS_TEXT[s] || s }
function runName(id) {
  const r = runs.value.find(x => x.id === id)
  return (r && (r.label || r.id)) || id
}

/* 🔴 **样本不足时只给绝对条数、⛔ 不给任何比率**（设计稿 §5.5）——
   这条判据在服务端（`summary.enough`，分母是 `judged`），这里只负责照它办。
   ⛔ 别在前端自己用 `judged / total` 算一个百分比出来：那就是在编第二份口径。 */
function summaryLine(s) {
  if (!s) return '—'
  const parts = [`可判 ${s.judged} 条`, `判不了 ${s.unknown} 条`]
  if (!s.enough) {
    parts.push(`样本不足（< ${minCases.value}）`)
  } else {
    const bs = Object.keys(s.buckets || {}).map(k => `${bucketLabel(k)} ${s.buckets[k]}`)
    parts.push(bs.length ? bs.join(' · ') : '没有分桶数据')
  }
  /* 🆕 人工评分：只计数 + 覆盖度，⛔ 不给"哪边更好"（§5.4）。
     ⚠️ 覆盖度必须一起显示：只报「好 2 · 一般 1」会让 3 条已评看起来像评了全部。 */
  if (s.human) {
    parts.push(`人评：好 ${s.human.good} · 一般 ${s.human.fair} · 差 ${s.human.bad}`
      + `（已评 ${s.human.rated}/${s.total}）`)
  } else {
    parts.push('人评：服务端没回计数')
  }
  return parts.join(' ｜ ')
}

/*: 配对表里**一行**的差异标签。🔴 只描述"两边判定一不一样"，
   ⛔ 不出现"谁更好 / 改善 / 胜出"这类结论（设计稿 §5.4）。
   ⚠️ 它同时是筛选的键：`diff`（判定不同）/ `miss`（一侧没跑到）/ `same`。 */
function diffTag(p) {
  const a = p.a, b = p.b
  if (!a && !b) return { k: 'miss', t: '两侧都没跑到' }
  if (!a) return { k: 'miss', t: 'A 没跑到' }
  if (!b) return { k: 'miss', t: 'B 没跑到' }
  if (a.verdict === b.verdict) return { k: 'same', t: '两侧相同' }
  return { k: 'diff', t: `A「${bucketLabel(a.verdict)}」→ B「${bucketLabel(b.verdict)}」` }
}

const cmpAll = computed(() =>
  (cmp.value && cmp.value.compare && cmp.value.compare.pairs) || [])

const cmpPairs = computed(() => {
  if (cmpFilter.value === 'diff') {
    return cmpAll.value.filter(p => diffTag(p).k === 'diff' || diffTag(p).k === 'miss')
  }
  if (cmpFilter.value === 'b_bad') {
    return cmpAll.value.filter(p => p.b && p.b.verdict !== 'completed')
  }
  return cmpAll.value
})

/*: 🔴 描述性计数，不是结论：数"判定一不一样"，⛔ 不算"哪边更好"。 */
const cmpCounts = computed(() => {
  let diff = 0, miss = 0, bBad = 0
  for (const p of cmpAll.value) {
    const k = diffTag(p).k
    if (k === 'diff') diff += 1
    if (k === 'miss') miss += 1
    if (p.b && p.b.verdict !== 'completed') bBad += 1
  }
  return { total: cmpAll.value.length, diff, miss, bBad }
})

/*: 配对表里的**一格**。⚠️ 只放事实，⛔ 不算 delta / 胜负（设计稿 §5.4）——
   这个组件里出现任何"谁更好"的字样，就等于把一份观察写成了一个结论。
   做成组件而不是内联模板，是因为它要在两个格子里渲染**完全同形**的东西：
   两边的字段一旦不一致，"哪边好"就会被表格的版式本身暗示出来。 */
const SideCell = {
  props: { side: { type: Object, default: null } },
  setup(props) {
    return () => {
      const s = props.side
      if (!s) {
        /* ⚠️ 缺行**照样画**：写成"--"或直接不画，都会让"这一侧少跑了几条"从表上消失。 */
        return h('div', { class: 'ev-side ev-side-none' }, '没有结果（这一侧没跑到这一条）')
      }
      const rows = [
        h('div', { class: 'ev-side-v' }, bucketLabel(s.verdict)),
      ]
      if (s.unfinished) rows.push(h('div', { class: 'ev-side-u' }, s.unfinished))
      rows.push(h('div', { class: 'ev-side-m' },
        `轮次 ${s.iters} · ${fmtMs(s.elapsed_ms)}`))
      rows.push(h('div', { class: 'ev-side-t' }, s.tools.length ? s.tools.join(' → ') : '（没调工具）'))
      if (s.answer) rows.push(h('div', { class: 'ev-side-a' }, s.answer))
      if (s.error) rows.push(h('div', { class: 'ev-side-err' }, s.error))
      /* 🔴 `denied_tools` 是**三态**：`null` = 没采到（⛔ 别说成"没有被拒"），
         `[]` = 知道、一次都没被拒。塌成一句话就等于把"不知道"读成"没问题"。 */
      if (s.denied_tools === null || s.denied_tools === undefined) {
        rows.push(h('div', { class: 'ev-side-w' }, '拦下的工具：没采到（未知）'))
      } else if (s.denied_tools.length) {
        rows.push(h('div', { class: 'ev-side-w' }, '拦下：' + s.denied_tools.join('、')))
      }
      /* 🆕 人工评分：**可选**（⛔ 不强制评完）。点已选中的那档不重复发请求；
         「清除」是显式第四颗，⛔ 别用"再点一次取消"那种隐式语义（看不见、点错也不自知）。 */
      if (s.item_id) {
        rows.push(h('div', { class: 'ev-rate' }, [
          h('span', { class: 'ev-rate-k' }, '人评'),
          ...RATING_OPTS.map(o => h('button', {
            type: 'button',
            class: ['ev-rate-b', s.rating === o.v ? 'on' : ''],
            disabled: !!rateBusy[s.item_id],
            onClick: () => rateItem(s, o.v),
          }, o.t)),
          h('button', {
            type: 'button',
            class: ['ev-rate-b', 'ev-rate-clear'],
            disabled: !s.rating || !!rateBusy[s.item_id],
            onClick: () => rateItem(s, ''),
          }, '清除'),
        ]))
        if (s.rated_by) {
          rows.push(h('div', { class: 'ev-rate-by' }, '评于 ' + s.rated_by))
        }
      }
      return h('div', { class: 'ev-side' }, rows)
    }
  },
}

function fmtMs(ms) {
  const n = Number(ms || 0)
  return n >= 1000 ? (n / 1000).toFixed(1) + ' s' : n + ' ms'
}

/*: 时间线一格里的一行（名字 + 三态事实）。做成组件是为了**同一个函数产出的三态**
   在两处渲染得完全同形 —— 内联模板里手写两遍必然漂（`SideCell` 同一个理由）。 */
const TlRow = {
  props: { name: { type: String, required: true }, fact: { type: Object, required: true } },
  setup(props) {
    return () => h('div', { class: 'ev-tl-f' }, [
      h('div', { class: 'ev-tl-k' }, props.name),
      h('div', { class: 'ev-tl-v k-' + props.fact.k }, props.fact.t),
    ])
  },
}

/*: 「勾选」列的三态。🔴 `null` ＝ 快照里**没有这个键**（那次没留下这个信息）
   ⛔ 绝不能与 `[]`（知道、一条都没勾）合成一句话 —— 那正是这一条时间线要回答的问题
   （`runs_timeline` 的 docstring：「⛔ 不许用 `or []` 兜底」）。
   一个说"当时没勾"，一个说"当时不知道"，两者的处置完全相反。 */
function tlPicked(v) {
  if (v === null || v === undefined) return { k: 'unknown', t: '没记录（这次回放没留下这一项）' }
  if (!v.length) return { k: 'none', t: '没有勾' }
  return { k: 'some', t: v.join('、') }
}

/* ═══════════════════════════════════════════════════════════════════════
   🆕 批 14b：把两条**升序**的线并成一条（时间线的尾端）
   ═══════════════════════════════════════════════════════════════════════

   🔴🔴 **为什么归并在前端**：服务端刻意回了**两个平级数组**，⛔ 不并进
   `timeline` —— 因为两者**不是同一种东西**（一个是回放、有状态有进度；
   一个是配置迁移、没有 run）。并进去就得给每一段补一堆空值，
   读侧从此分不清"字段为空"与"这条本就没有这个字段"。
   ⇒ 代价是**这份归并实现必须配一条变异**（`checks/` 的 V12）：
   "把变更全排到末尾"必须让检查变红，否则它与 M7（时间线被 reverse）是同一类假绿。

   ⚠️ 两边都是 `created_at, id` 升序（服务端各自 `order_by` 的），
   所以按同一个键并就能复现一条全局有序的线。
   ⚠️ `created_at` 是**秒级**的 ⇒ **同一秒内的先后不作解读**（`config_changes.py`
   的 docstring 已写）。这里用 id 兜一个**确定性**的顺序，⛔ 那**不是**一个时间断言。 */
function _tie(v) {
  // 缺时间戳的排到最后：它**不是**"最早"，只是"不知道什么时候"。
  return (v.created_at || '￿') + '|' + (v.id || '')
}

const tlMerged = computed(() => {
  const a = timeline.value, b = changes.value
  const out = []
  let i = 0, j = 0
  while (i < a.length || j < b.length) {
    let takeA
    if (i >= a.length) takeA = false
    else if (j >= b.length) takeA = true
    else takeA = _tie(a[i]) <= _tie(b[j])
    if (takeA) {
      // `_i` = 它在 `timeline` 里的下标（**回放序号**），⛔ 不是合并后的位置：
      // 中间夹了变更行时，序号必须还是"第几次回放"。
      const run = a[i]
      out.push(Object.assign({ _k: 'run', _i: i }, run))
      i += 1
    } else {
      out.push(Object.assign({ _k: 'change' }, b[j]))
      j += 1
    }
  }
  return out
})

/*: 默认窗口的起点 = **倒数第二次回放**在合并数组里的下标（不够两次回放 ⇒ 0，即全显示）。
   ⚠️ 不是"最后 N 段"：最后几段可能全是配置变更，那样一组完整的前后都看不到。
   ⚠️ 收起的段由 `v-show` 隐藏（仍在 DOM 里）—— 渲染烟测按 HTML 文本判段序，
   这里改成 `v-if` 会让那几条判据变成"测一个被删掉的区间"。 */
const tlWindowStart = computed(() => {
  const m = tlMerged.value
  let seen = 0
  for (let i = m.length - 1; i >= 0; i -= 1) {
    if (m[i]._k !== 'run') continue
    seen += 1
    if (seen === 2) return i
  }
  return 0
})

/*: 时间线**尾端**是不是一次"改了但还没跑"的变更。
   🔴 是的话在时间线上方给一条提示 —— 这正是「按一次改动来评估」的入口：
   否则用户看到改动行，却不知道下一步该做什么。 */
const pendingChange = computed(() => {
  const m = tlMerged.value
  if (!m.length) return null
  const last = m[m.length - 1]
  return last._k === 'change' ? last : null
})

/*: 变更的两种 `kind`。⚠️ 后端只会有这两种（`config_changes.KIND_*`）——
   第三种到这里说明后端加了新类型而界面没跟上，**如实显示原串**，⛔ 不猜一个中文名。 */
function chKind(k) {
  if (k === 'skill_body') return '技能正文'
  if (k === 'skills_enabled') return '技能勾选'
  return String(k == null ? '（未知变更）' : k)
}

function chName(t) {
  if (t.kind === 'skill_body') return t.target ? '正文（' + t.target + '）' : '正文'
  if (t.kind === 'skills_enabled') return '勾选'
  return '变更'
}

/*: 值的三态。🔴 `null` ＝ **观测不到**（没装过 / 读不出 / 卸载后没有新状态），
   ⛔ 与 `[]`（知道、一条都没勾）**必须分开说** —— 与 `tlPicked` 同一条纪律。 */
function chVal(kind, v) {
  if (v === null || v === undefined) return null
  if (kind === 'skills_enabled') {
    if (!Array.isArray(v)) return String(v)
    return v.length ? v.join('、') : '（一条都没勾）'
  }
  return String(v)
}

function chArrow(t) {
  const b = chVal(t.kind, t.before)
  const a = chVal(t.kind, t.after)
  /* 🔴 `after` 空 ⇒ **卸载**（后端只为卸载写 `after=null`）⇒ 说"已卸载"，
     ⛔ 别写成 `→ （无）`：那读起来像"改成了一个空值"。 */
  const right = (a === null) ? '已卸载' : a
  const left = (b === null) ? '（之前没有）' : b
  return { k: 'some', t: left + ' → ' + right }
}

/*: 正文列 —— ⚠️ 空表**不是**一种事：一条都没跑完时它是"还没跑到"，
   ⛔ 不是"跑过的那些都没用到技能"（后者是句会被读成结论的话，而它是假的）。 */
function tlVersions(t) {
  const vs = Array.isArray(t.versions) ? t.versions : []
  if (vs.length) return { k: 'some', t: vs.join('、') }
  if (!t.done_items) return { k: 'unknown', t: '还没跑出条目' }
  return { k: 'none', t: '跑过的条目都没用到上传技能' }
}

/*: 流程列。🔴 **空串是"明确关掉"**（配置层用真值判 ⇒ 关流程必须真发空串），
   ⛔ 与 `null`（没记录）不同义 —— 把两者并成一格，等于让"关掉了"和"不知道"长得一样。 */
function tlFlow(v) {
  if (v === null || v === undefined) return { k: 'unknown', t: '没记录' }
  if (v === '') return { k: 'none', t: '关掉了（这次没挂流程）' }
  return { k: 'some', t: String(v) }
}

/* 🔴 一键对比**相邻两段**：A = 早的那次、B = 晚的那次（"改动前后"的读法）。
   ⛔ 不走 `setSide` —— 那是个**开关**（再点一次会取消选中），而这里要的是把前后
   一次性钉死。 */
function comparePair(prevId, nextId) {
  aId.value = prevId
  bId.value = nextId
  pickedRuns.value = [prevId, nextId]
  cmp.value = null
  cmpState.value = 'loading'
  pane.value = 'compare'
  loadCompare()
}

/* ── 勾选两次回放来对比 ──────────────────────────────────────────────── */

function pickRun(id) {
  const i = pickedRuns.value.indexOf(id)
  if (i >= 0) {
    pickedRuns.value.splice(i, 1)
  } else {
    if (pickedRuns.value.length >= 2) pickedRuns.value.shift()
    pickedRuns.value.push(id)
  }
  /* ⚠️ 只勾 0/1 条时把 A/B 清掉：留着旧 A/B 会让「逐条对比」页显示上一次的结果，
     而左侧勾选框看起来是"还没选好"。 */
  if (pickedRuns.value.length !== 2) {
    aId.value = pickedRuns.value[0] || ''
    bId.value = ''
    cmp.value = null
  }
}

function clearPicked() {
  pickedRuns.value = []
  aId.value = ''
  bId.value = ''
  cmp.value = null
}

/*: 把勾选的两条按**时间**排成 A（早）/ B（晚）——
   "改动前后"就该这么读，⛔ 不按勾选顺序：先勾后勾不代表谁前谁后。 */
function comparePicked() {
  const rs = pickedRuns.value
    .map(id => runs.value.find(r => r.id === id))
    .filter(Boolean)
    .sort((x, y) => String(x.created_at || '').localeCompare(String(y.created_at || '')))
  if (rs.length < 2) return
  aId.value = rs[0].id
  bId.value = rs[1].id
  cmp.value = null
  cmpState.value = 'loading'
  pane.value = 'compare'
  loadCompare()
}

/*: 「逐条对比」页签里的兜底入口：用**最近两次回放**直接开比。
   ⚠️ 按 `created_at` 排序取最后两条（服务端 `runs` 是降序，但别依赖它）——
   先勾后勾不代表谁前谁后，时间才是"改动前后"的读法。 */
function compareLatest() {
  const rs = runs.value.slice().sort((x, y) =>
    String(x.created_at || '').localeCompare(String(y.created_at || '')))
  if (rs.length < 2) return
  const a = rs[rs.length - 2]
  const b = rs[rs.length - 1]
  aId.value = a.id
  bId.value = b.id
  pickedRuns.value = [a.id, b.id]
  cmp.value = null
  cmpState.value = 'loading'
  pane.value = 'compare'
  loadCompare()
}

function setSide(side, id) {
  if (side === 'a') aId.value = aId.value === id ? '' : id
  else bId.value = bId.value === id ? '' : id
  pickedRuns.value = [aId.value, bId.value].filter(Boolean)
  cmp.value = null
  if (aId.value && bId.value) {
    pane.value = 'compare'
    loadCompare()
  }
}

/* ── 自动刷新 ────────────────────────────────────────────────────────── */

let pollTimer = null

function stopPoll() {
  if (pollTimer) {
    clearTimeout(pollTimer)
    pollTimer = null
  }
}

/*: 有回放在跑就每 4 秒刷新一次。🔴 原先只能手点「刷新」——
   一次 20 条串行要几分钟，用户看到的是"进度永远不动"。 */
function schedulePoll() {
  stopPoll()
  /* ⚠️ 渲染烟测走 SSR：那里没有 `window`，挂着定时器会让 Node 进程不退。 */
  if (typeof window === 'undefined') return
  if (!runs.value.some(r => r.status === 'running')) return
  pollTimer = setTimeout(async () => {
    if (typeof document === 'undefined' || !document.hidden) await refreshRuns(true)
    schedulePoll()
  }, 4000)
}

onUnmounted(stopPoll)

/* ── 读取 ────────────────────────────────────────────────────────────── */

async function loadSets() {
  setsState.value = 'loading'
  setMsg.value = ''
  try {
    const d = await app.evalListSets()
    sets.value = Array.isArray(d.sets) ? d.sets : []
    setsState.value = 'ok'
    /* ⚠️ 刷新后**把已经不存在的选中项清掉**：留着的话"当前集合"下拉会显示空白，
       而下面的用例表还停在上一个集合 —— 两者说的不是一件事。 */
    if (setId.value && !sets.value.some(s => s.id === setId.value)) setId.value = ''
    if (!setId.value && sets.value.length) await pickSet({ target: { value: sets.value[0].id } })
  } catch (e) {
    /* 🔴 失败时**必须把旧清单清掉**：403 之后留在屏幕上的那份看起来与成功一模一样。 */
    sets.value = []; cases.value = []; setId.value = ''
    setsState.value = 'error'
    setMsg.value = (e && e.status === 403) ? '无权查看（本屏仅超级管理员）'
      : ((e && e.message) || '评估集读取失败')
  }
}

async function pickSet(ev) {
  setId.value = ev.target.value
  cases.value = []; report.value = null; cmp.value = null
  aId.value = ''; bId.value = ''; pickedRuns.value = []
  caseMsg.value = ''; runsMsg.value = ''; reportMsg.value = ''; cmpMsg.value = ''
  reportState.value = 'idle'; cmpState.value = 'idle'
  if (!setId.value) {
    caseState.value = 'idle'; runs.value = []; timeline.value = []; changes.value = []
    stopPoll()
    return
  }
  await Promise.all([loadCases(), loadRuns()])
  /* 🔴 有改动/回放就直接把"最近改动"摆在面前；一条都没有时才落到"用例"。 */
  pane.value = tlMerged.value.length ? 'changes' : 'cases'
}

async function loadCases() {
  if (!setId.value) return
  const sid = setId.value
  caseState.value = 'loading'
  caseMsg.value = ''
  try {
    const d = await app.evalGetSet(sid)
    /* ⚠️ 请求在途时用户可能又切了集合 ⇒ 这一份**不是**当前集合的用例。
       不加这道判断的话，新集合的下拉配着旧集合的用例表，两边说的不是一件事。 */
    if (sid !== setId.value) return
    cases.value = Array.isArray(d.cases) ? d.cases : []
    maxCases.value = Number(d.max_cases || 0)
    caseState.value = 'ok'
  } catch (e) {
    if (sid !== setId.value) return
    cases.value = []
    caseState.value = 'error'
    caseMsg.value = (e && e.message) || '用例读取失败'
  }
}

async function loadRuns() {
  await refreshRuns(false)
}

async function refreshRuns(silent) {
  if (!setId.value) return
  /* ⚠️ **不挡并发**：挡掉的话，切集合时新集合的那次 `loadRuns` 会被"上一次还在跑"
     直接吞掉（而它顺带排的那次轮询，看的还是旧集合的 `runs` ⇒ 可能根本不排）
     —— 表现是"切过去之后列表一直空着"。并发靠下面的 `sid` 判定兜住。 */
  const sid = setId.value
  /* 在途计数：切集合会并发两次请求，谁先回来都不能把"读取中"提前关掉。 */
  _runsInflight += 1
  if (!silent) runsBusy.value = true
  try {
    const d = await app.evalListRuns(sid)
    /* ⚠️ 同 `loadCases`：在途时切了集合 ⇒ 这一份不能写到屏幕上。 */
    if (sid !== setId.value) return
    runs.value = Array.isArray(d.runs) ? d.runs : []
    /* ⚠️ 两个键**同一次请求**回下来（同一个端点，`agent_routes.eval_list_runs`）——
       所以不存在"挑选用新的、时间线还是旧的"。缺 `timeline` 只可能**这一次响应**
       少了它（老服务端）⇒ 渲染成"没有时间线"，⛔ 不拿 `runs` 反推一条出来。 */
    timeline.value = Array.isArray(d.timeline) ? d.timeline : []
    /* 🆕 批 14b：缺 `changes` 只可能**这一次响应**少了它（老服务端）⇒ 渲染成"没有变更"，
       ⛔ 不从 `timeline` 的相邻两段反推一条出来（那是**猜**，而猜出来的变更行
       与真记录长得一模一样）。 */
    changes.value = Array.isArray(d.changes) ? d.changes : []
    if (!silent) runsMsg.value = ''
  } catch (e) {
    if (sid !== setId.value) return
    /* 🔴 失败时两个都要清：只清一个的话，刷新失败后屏幕上会留着**上一个集合**的时间线
       —— 而"当前集合"下拉已经跳到新集合了，两者说的不是一件事。
       ⚠️ 轮询失败不清：那会把屏幕闪成空态，而它 4 秒后还会再试。 */
    if (!silent) {
      runs.value = []; timeline.value = []; changes.value = []
      runsMsg.value = (e && e.message) || '回放列表读取失败'
    }
  } finally {
    _runsInflight -= 1
    if (!_runsInflight) runsBusy.value = false
    schedulePoll()
  }
}

async function createSet() {
  creating.value = true
  setMsg.value = ''
  try {
    const d = await app.evalCreateSet(newName.value, newNote.value, [])
    showNewSet.value = false; newName.value = ''; newNote.value = ''
    await loadSets()
    if (d.set_id) await pickSet({ target: { value: d.set_id } })
  } catch (e) {
    setMsg.value = (e && e.message) || '创建失败'
  }
  creating.value = false
}

/* 🔴 「从历史挑」的列表**按需拉**（不在 `onMounted` 里）：它是一次全表扫提问正文，
   而大多数时候用户是来录入或发起回放的。 */
async function startAddFromHistory() {
  showHist.value = true
  pickState.value = 'loading'
  histMsg.value = ''
  try {
    const d = await app.evalRecentQuestions(50)
    history.value = Array.isArray(d.questions) ? d.questions : []
    /* ⚠️ `note` 是**服务端**发的口径（"只列出出过答案的那些"）—— 原样显示，
       ⛔ 不在前端重写一遍：那是第二份真值，后端改了口径这里会静默说谎。 */
    historyNote.value = d.note || ''
    pickState.value = 'ok'
  } catch (e) {
    history.value = []; historyNote.value = ''
    pickState.value = 'error'
    histMsg.value = (e && e.message) || '历史提问读取失败'
  }
}

async function addPicked() {
  await addCases(pickedHist.value)
  pickedHist.value = []
}

async function addManual() {
  const lines = manual.value.split('\n').map(x => x.trim()).filter(Boolean)
  await addCases(lines)
  if (manual.value.trim()) manual.value = ''
}

async function addCases(list) {
  if (!list.length || !setId.value) return
  adding.value = true; caseMsg.value = ''
  try {
    await app.evalAddCases(setId.value, list)
    await loadCases()
  } catch (e) {
    /* ⚠️ 提示归**调用点**（`api()` 自己一字不弹）—— 本仓反馈层既有纪律。
       超上限时 `detail` 是人话（"一个评估集最多 20 条用例（现有 18 条…）"），原样显示。 */
    caseMsg.value = (e && e.message) || '追加失败'
  }
  adding.value = false
}

async function startRun() {
  runMsg.value = '正在发起…'; runOk.value = false
  try {
    const d = await app.evalStartRun(setId.value, {
      label: label.value,
      enable_masking: !!ctx.enable_masking,
      /* ⚠️ 空输入框 ⇒ `max_rows` 是 `''`（`v-model.number` 对空串给空串）⇒ 转成 `null`
         提交。提交 `''` 会被 Pydantic 拒（`int | None` 收不下空串）。 */
      max_rows: (ctx.max_rows === '' || ctx.max_rows === null) ? null : Number(ctx.max_rows),
    })
    runOk.value = true
    runMsg.value = '已发起（' + d.total_items + ' 条，串行跑，可能要几分钟）'
    pane.value = 'changes'
    await refreshRuns(true)
  } catch (e) {
    runOk.value = false
    runMsg.value = (e && e.message) || '发起失败'
  }
}

/*: 🔴 进行中的回放**删不得**：执行体还在往 `agent_eval_items` 里写，删完那几行会
    变成挂在不存在的 run 上的孤儿（`evaluation.delete_run` 那段注释）。后端回 409，
    这里是同一条规则的**前置呈现**（`disabled` + 说明原因）。
    ⚠️ 按钮的 `disabled` 与 `title` 共用这一个判据 —— 两处各写一份 `status === 'running'`，
    改一处忘另一处就是"按钮灰着、悬停却说着可以删"或反过来。 */
function isRunning(r) { return r.status === 'running' }

function canDelete(r) {
  return !isRunning(r) && deleting.value !== String(r.id)
}

async function deleteRun(r) {
  const id = String(r.id)
  if (!canDelete(r)) return
  /* 🔴 两击确认（`arm.js`）：第一击只武装，第二击才真删。 */
  if (!press(id)) return
  deleting.value = id
  runsMsg.value = ''
  try {
    await app.evalDeleteRun(id)
    /* 🔴 删完之后把它从**所有**指向它的状态里摘掉（A/B 选中、勾选、右栏报告与对比）。
       留着的话右栏会继续显示一份已经不存在的数据，而左栏那一行已经没了 ——
       用户会以为"删了但还在"，直到下一次请求才突然 404。 */
    if (aId.value === id) aId.value = ''
    if (bId.value === id) bId.value = ''
    pickedRuns.value = pickedRuns.value.filter(x => x !== id)
    if (!aId.value || !bId.value) {
      cmp.value = null; cmpState.value = 'idle'; cmpMsg.value = ''; rateMsg.value = ''
      if (pane.value === 'compare') pane.value = 'changes'
    }
    if (report.value && report.value.run && report.value.run.id === id) {
      report.value = null; reportState.value = 'idle'; reportMsg.value = ''
      if (pane.value === 'report') pane.value = 'changes'
    }
    await refreshRuns(true)
  } catch (e) {
    runsMsg.value = (e && e.message) || '删除失败'
  } finally {
    deleting.value = ''
  }
}

async function stopRun(id) {
  const key = String(id)
  if (stopping.value === key) return
  stopping.value = key
  try {
    const d = await app.evalStopRun(id)
    /* 🔴 `stopped: false` **不等于"没在跑"**（多副本时请求写进了库、由另一个实例消费）
       ⇒ 提示里不能说"已停止"，只能说"已请求"。 */
    app.t(d && d.stopped ? '已请求停止' : '已记录停止请求（可能在别的实例上跑，稍后刷新看）')
    await refreshRuns(true)
  } catch (e) {
    app.t(((e && e.message) || '请求停止失败'), 'error')
  } finally {
    stopping.value = ''
  }
}

async function loadReport(id) {
  reportState.value = 'loading'
  reportMsg.value = ''
  pane.value = 'report'
  try {
    report.value = await app.evalReport(id)
    minCases.value = Number(report.value.min_cases || minCases.value)
    reportState.value = 'ok'
  } catch (e) {
    report.value = null
    reportState.value = 'error'
    reportMsg.value = (e && e.message) || '报告读取失败'
  }
}

async function loadCompare() {
  if (!aId.value || !bId.value) return
  /* ⚠️ **不挡重复进入**：`setSide` 在两边都选好时会自己发一次，而调用点（例如
     "与上一条对比"或烟测驱动）紧接着还会 `await` 一次。挡掉的话后者拿到的是
     "已经在加载"就返回，**渲染可能早于第一次请求落地** ⇒ 对比表整块空着。
     代价是一次重复请求（同样的 a/b、同样的结果），比"空表"便宜得多。 */
  cmpState.value = 'loading'; cmpMsg.value = ''; rateMsg.value = ''
  try {
    cmp.value = await app.evalCompare(aId.value, bId.value)
    minCases.value = Number(cmp.value.min_cases || minCases.value)
    cmpState.value = 'ok'
  } catch (e) {
    cmp.value = null
    cmpState.value = 'error'
    cmpMsg.value = (e && e.message) || '对比失败'
  }
}

/*: 🆕 给**一条答案**打人评分（或清除）。🔴 写入键是 `item_id`（⛔ 不是配对），
    所以同一条答案换一个比对对象时判断不跟着漂。
    ⚠️ 成功之后**重取一次对比**：三档计数与覆盖度是服务端算的，⛔ 前端不自己加减
    （第二份口径必然与"清除评分"这类路径漂开）。失败提示归**调用点**（`api()` 一字不弹）。 */
async function rateItem(side, rating) {
  if (!side || !side.item_id || rateBusy[side.item_id]) return
  const next = rating || ''
  if (next === (side.rating || '')) return
  rateBusy[side.item_id] = true
  rateMsg.value = ''
  try {
    const out = await app.evalRateItem(side.item_id, next)
    side.rating = out.rating || ''
    side.rated_by = out.rated_by || ''
  } catch (e) {
    rateMsg.value = '评分没保存：' + ((e && e.message) || '未知错误')
  } finally {
    delete rateBusy[side.item_id]
  }
  if (!rateMsg.value) await loadCompare()
}

onMounted(loadSets)
</script>
