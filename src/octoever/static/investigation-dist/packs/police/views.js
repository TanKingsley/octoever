/* ============================================================
   公安行业包 —— 页面视图
   每页 = (data) => html；图表 / 事件绑定放 afterRender
   ============================================================ */
window.PACK.pages = {
  /* ---------- 研判总览 ----------
     🔴 骨架：实现在 `live.js::loadOverview`（一屏四块：运行台账 / 待处理 /
        自动研判 / 最近报告）。⛔ 别往这里加案件数/趋势/辖区 —— 这一屏回答的是
        「研判跑得怎么样、哪几件要我处理」，警情数字在大屏（`/bigscreen`）。
        这个函数在 loader 跑之前就会被 `FW.switch` 调一次，写演示数字会先闪一帧。 */
  overview() {
    return '<div class="empty">研判总览：正在载入…</div>';
  },

  /* ---------- 研判驾驶舱 ----------
     🔴 这里只是**骨架**：真实现全在 `framework/inv-ops.js`（ES module，由
        live.js 的 LOADERS 动态 import 后整块重画）。⛔ 别往这里加演示数字 ——
        这个函数在 loader 跑之前就会被 `FW.switch` 调一次。 */
  cockpit() {
    return '<div class="empty">研判驾驶舱：正在载入…</div>';
  },

  /* ---------- 研判图谱 ----------
     🔴 骨架：实现在 `live.js::loadGraphPage`。2026-11-29 起这里也是**唯一的研判入口**
        —— 原「研判工作台」与它是同一条链路（同端点、同一份步骤/图/结论），
        已合并：默认一句话 + 开始研判，参数折进「高级选项」，证据包导出也搬了过来。
        ⛔ 别在这里放示例节点 —— 图上每一个点都会被当成真的研判结果读。 */
  graph() {
    return '<div class="empty">研判图谱：正在载入…</div>';
  },

  /* ---------- 自动研判（计划） ----------
     🔴 同样是**骨架**：实现在 `framework/inv-ops.js::renderPlans`。
        列表/表单都必须从 `/api/v1/investigation/plans` 读 —— ⛔ 别在这里放示例计划
        （一条假计划会被当成真的定时任务读）。 */
  plans() {
    return '<div class="empty">自动研判：正在载入…</div>';
  },

  /* ---------- 研判工作台 ----------
     🔴 2026-11-29 已删除：这一页与「研判图谱」调同一个 `/entity-graph/query`，
        产出同一份步骤 / 图 / 结论 —— 用户原话「没啥区别啊」。合并后只剩 graph
        一屏（默认一句话+开始研判，参数折叠），导航里也没有 workbench 了。
        ⛔ 别把这块模板搬回来：它里面的线索/结论/置信度全是原型编的。 */

  /* ---------- 重复警情与串并 ----------
     🔴 骨架：实现在 `live.js::loadClusters`（左：串并处置台账 —— 统计条 / 筛选页签 /
        带成员与就地处置的卡片；右：上卡=研判摘要 + 操作按钮 ｜ 相似度构成，
        下卡=簇内警情明细）。
        2026-11-29 曾撤下原型的「簇 C-021 成员明细」与「串并依据 · 四维权重 35/25/20/20」，
        因为当时的簇来自 `cluster.py`（按「≥2 起案件共用同一身份实体」连通分组），
        **没有**四维权重。现在的候选簇来自 `entity_graph/similarity_*`：
        `build_candidates()` 真的按 spec 声明的各维加权打分，
        `evidence[]` 带 weight 与 score ⇒ 明细与权重都可以照实画。
        ⚠️ 两个来源别混：图谱页的簇仍是身份连通（无权重），本屏是特征相似簇。
        ⛔ 别把原型模板搬回来：这个函数在 loader 跑之前就会被调一次，假数据会先闪一帧。
        ⚠️ 卡片外壳**必须留着**（title 原样）：`loadClusters` 按标题找左卡、
        按顺序找右栏两张卡；上卡里的 `#cluSummary` / `#cluBasis` 是卡内左右两块。 */
  clusters() {
    return `
    <div class="topic-grid clu-grid">
      <div class="clu-left">
        <div class="card">
          <div class="card-hd"><h3>重复警情聚类 · 串并研判</h3><span class="more">—</span></div>
          <div class="card-bd"><div class="empty">正在读取本空间的串并处置记录…</div></div>
        </div>
      </div>
      <div class="right-col">
        <div class="card">
          <div class="card-hd"><h3>簇详情与处置</h3><span class="more">研判摘要 · 相似度构成</span></div>
          <div class="card-bd">
            <div class="clu-top">
              <div class="clu-sum" id="cluSummary"><div class="empty">正在读取候选簇…</div></div>
              <div class="clu-basis" id="cluBasis"><div class="empty">…</div></div>
            </div>
          </div>
        </div>
        <div class="card">
          <div class="card-hd"><h3>簇内警情明细</h3><span class="more">选中簇</span></div>
          <div class="card-bd"><div class="empty">正在读取候选簇…</div></div>
        </div>
      </div>
    </div>`;
  },

  /* ---------- 重点人员与布控（批 1：人员主索引） ----------
     🔴 真实现全在 `live.js::loadPersons`。这一页只放**骨架**，⛔ 写演示人员/
        风险分/车牌 —— 人员数据“一按就露馅”，会被当成真实身份。
        数据来源 = 客户库 case_suspect / case_victim 的派生索引；
        布控规则/命中在后续批次，未落地前不在这页画“已布控”。 */
  persons() {
    return `
    <div class="psn-page">
      <div class="psn-pane" data-psn-pane="people">
        <div class="card psn-left-card">
          <div class="card-hd"><h3>人员清单</h3>
            <span class="more" id="psnCount">正在读取…</span></div>
          <div class="card-bd">
            <div class="psn-left-fixed">
              <label class="psn-search">
                <input id="psnSearch" type="search"
                  placeholder="按姓名或证件号检索" aria-label="检索人员">
              </label>
              <div class="psn-kpis psn-kpis-left">
                <div class="psn-kpi accent"><span>人员总数</span><b id="psnKpiTotal">—</b></div>
                <div class="psn-kpi"><span>待确认</span><b id="psnKpiCand">—</b></div>
                <div class="psn-kpi ok"><span>已列管</span><b id="psnKpiWatch">—</b></div>
                <div class="psn-kpi amber"><span>挂起</span><b id="psnKpiCond">—</b></div>
              </div>
              <div class="psn-list-note" id="psnMeta">正在读取人员索引…</div>
              <div class="psn-list-filters">
                <div class="psn-filter-rows">
                  <div class="psn-pills" id="psnRole" role="group" aria-label="角色筛选">
                    <span class="psn-pill-label">角色</span>
                    <button type="button" class="psn-pill on" data-value="">全部</button>
                    <button type="button" class="psn-pill" data-value="suspect">嫌疑人</button>
                    <button type="button" class="psn-pill" data-value="victim">受害人</button>
                    <button type="button" class="psn-pill psn-more" id="psnMoreRisk"
                      aria-expanded="false">更多</button>
                  </div>
                  <div class="psn-pills" id="psnRisk" role="group" aria-label="风险筛选" hidden>
                    <span class="psn-pill-label">风险</span>
                    <button type="button" class="psn-pill on" data-value="">全部</button>
                    <button type="button" class="psn-pill" data-value="high">高风险</button>
                    <button type="button" class="psn-pill" data-value="medium">中风险</button>
                    <button type="button" class="psn-pill" data-value="low">低风险</button>
                  </div>
                  <div class="psn-pills" id="psnRecent" role="group"
                    aria-label="最近涉案时间筛选" hidden>
                    <span class="psn-pill-label">时间</span>
                    <button type="button" class="psn-pill on" data-value="">全部</button>
                    <button type="button" class="psn-pill" data-value="7">近 7 天</button>
                    <button type="button" class="psn-pill" data-value="30">近 30 天</button>
                    <button type="button" class="psn-pill" data-value="90">近 90 天</button>
                  </div>
                  <div class="psn-pills" id="psnQ1" role="group"
                    aria-label="串并价值筛选" hidden>
                    <span class="psn-pill-label">串并</span>
                    <button type="button" class="psn-pill on" data-value="">全部</button>
                    <button type="button" class="psn-pill" data-value="A">Q1 高价值</button>
                    <button type="button" class="psn-pill" data-value="B">Q1 一般</button>
                  </div>
                  <div class="psn-pills" id="psnQ2" role="group"
                    aria-label="Q2 危害性筛选" hidden>
                    <span class="psn-pill-label">危害性</span>
                    <button type="button" class="psn-pill on" data-value="">全部</button>
                    <button type="button" class="psn-pill" data-value="high">高</button>
                    <button type="button" class="psn-pill" data-value="medium">中</button>
                    <button type="button" class="psn-pill" data-value="low">低</button>
                    <button type="button" class="psn-pill" data-value="none">无</button>
                  </div>
                  <div class="psn-pills" id="psnHit" role="group"
                    aria-label="布控命中筛选" hidden>
                    <span class="psn-pill-label">命中</span>
                    <button type="button" class="psn-pill on" data-value="">全部</button>
                    <button type="button" class="psn-pill" data-value="any">有命中</button>
                    <button type="button" class="psn-pill" data-value="open">待处置</button>
                    <button type="button" class="psn-pill" data-value="new">新命中</button>
                    <button type="button" class="psn-pill" data-value="acknowledged">已签收</button>
                    <button type="button" class="psn-pill" data-value="handled">已处置</button>
                  </div>
                  <div class="psn-pills" id="psnState" role="group"
                    aria-label="人员状态筛选"
                    title="状态：已列管 / 待确认 / 人工挂起 / 暂不具备条件 / 已排除 / 普通">
                    <span class="psn-pill-label">状态</span>
                    <button type="button" class="psn-pill on" data-value="">全部</button>
                    <button type="button" class="psn-pill" data-value="confirmed">已列管</button>
                    <button type="button" class="psn-pill" data-value="expired">列管到期</button>
                    <button type="button" class="psn-pill" data-value="candidate">待确认</button>
                    <button type="button" class="psn-pill" data-value="suspended">挂起</button>
                    <button type="button" class="psn-pill" data-value="conditional">暂不具备</button>
                    <button type="button" class="psn-pill" data-value="excluded">已排除</button>
                    <button type="button" class="psn-pill" data-value="none">普通</button>
                    <button type="button" class="psn-pill" data-value="repeat_victim">重复受害</button>
                    <button type="button" class="psn-pill" data-value="v_pending">待保护</button>
                    <button type="button" class="psn-pill" data-value="v_due">回访超期</button>
                    <button type="button" class="psn-pill" data-value="v_contacted">已回访</button>
                    <button type="button" class="psn-pill" data-value="v_educated">已宣防</button>
                    <button type="button" class="psn-pill" data-value="v_excluded">保护排除</button>
                  </div>
                </div>
                <details class="psn-maint">
                  <summary aria-haspopup="menu">维护 ▾</summary>
                  <div class="psn-maint-body">
                    <button type="button" class="btn sm" id="psnRefreshIndex">
                      检测新案</button>
                    <button type="button" class="btn sm" id="psnRejudgeBatch">
                      重判挂起名单</button>
                    <button type="button" class="btn sm" id="psnSnapshotCenters">
                      回填快照簇心</button>
                    <button type="button" class="btn sm" id="psnExportMasked">
                      导出脱敏 CSV</button>
                    <button type="button" class="btn sm" id="psnExportRaw">
                      导出明文 CSV（管理员）</button>
                    <button type="button" class="btn sm" id="psnProfile">
                      数据体检</button>
                    <button type="button" class="btn sm" id="psnRebuild">
                      全量重建</button>
                  </div>
                </details>
              </div>
              <div class="psn-rows-meta" id="psnRowsMeta"></div>
              <div id="psnProfileBox"></div>
              <div class="psn-note" id="psnMsg"></div>
            </div>
            <div class="psn-left-scroll" id="psnList">
              <div class="empty">正在读取…</div>
            </div>
          </div>
        </div>
      </div>

      <div class="psn-pane" data-psn-pane="merge" hidden>
        <div class="psn-pane-hd">
          <div><h3>待核归并</h3>
            <p>系统只给候选；人工确认后再合并，防止把不同的人并成一个。</p></div>
          <button type="button" class="btn sm" data-psn-back="1">返回人员列表</button>
        </div>
        <div class="psn-split-grid">
          <div class="card">
            <div class="card-hd"><h3>身份待核</h3><span class="more">candidate / unresolved</span></div>
            <div class="card-bd">
              <div class="psn-note" id="psnCandMsg">正在读取待核人员…</div>
              <div id="psnCandList"></div>
            </div>
          </div>
          <div class="card">
            <div class="card-hd"><h3>人工覆盖</h3><span class="more">可撤销</span></div>
            <div class="card-bd">
              <div class="psn-note" id="psnOverrideMsg"></div>
              <div id="psnOverrideList"></div>
            </div>
          </div>
        </div>
      </div>

      <div class="psn-pane" data-psn-pane="rules" hidden>
        <div class="psn-pane-hd">
          <div><h3>布控规则</h3>
            <p>站内研判提醒，不下发警综/卡口；规则命中后进入「命中预警」。</p></div>
          <button type="button" class="btn sm" data-psn-back="1">返回人员列表</button>
        </div>
        <div class="card psn-rule-create-card">
          <div class="card-hd"><h3>新建规则</h3><span class="more">模板 + 条件编辑 + 试跑</span></div>
          <div class="card-bd">
            <div class="psn-toolbar">
              <input class="plan-input" id="psnRuleName" maxlength="128"
                placeholder="规则名称（留空用模板名）">
              <select class="plan-input" id="psnRuleTemplate" aria-label="布控模板"></select>
              <label class="psn-inline">冷却小时
                <input class="plan-input" id="psnRuleCooldown" type="number"
                  min="0" max="720" step="1" value="24"></label>
              <label class="psn-inline">优先级
                <input class="plan-input" id="psnRulePriority" type="number"
                  min="0" max="9999" step="1" value="0"></label>
              <button type="button" class="btn sm primary" id="psnRuleCreate">新建规则</button>
              <button type="button" class="btn sm" id="psnEvaluate">运行评估</button>
            </div>
            <div class="psn-note" id="psnRuleMsg">正在读取规则…</div>
          </div>
        </div>
        <div class="card">
          <div class="card-hd"><h3>现有规则</h3><span class="more">条件、互斥、命中统计</span></div>
          <div class="card-bd"><div id="psnRuleList"></div></div>
        </div>
      </div>

      <div class="psn-pane" data-psn-pane="hits" hidden>
        <div class="psn-pane-hd">
          <div><h3>命中预警</h3>
            <p>只展示规则命中的站内待办；签收、处理、排除都会留痕。</p></div>
          <span class="psn-filter-meta" id="psnHitMeta"></span>
          <button type="button" class="btn sm" data-psn-back="1">返回人员列表</button>
        </div>
        <div class="psn-hit-stats" id="psnHitStats"></div>
        <div class="psn-filterbar">
          <select class="plan-input" id="psnHitStatus" aria-label="命中状态">
            <option value="">全部状态</option>
            <option value="new">新命中</option>
            <option value="acknowledged">已签收</option>
            <option value="handled">已处理</option>
            <option value="dismissed">已排除</option>
          </select>
          <select class="plan-input" id="psnHitRule" aria-label="布控规则">
            <option value="">全部规则</option>
          </select>
          <input class="plan-input" id="psnHitQuery" maxlength="64"
            placeholder="人员 / 备注关键词" aria-label="人员或备注关键词">
          <button type="button" class="btn sm" id="psnHitRefresh">刷新</button>
          <button type="button" class="btn sm" id="psnHitExport">导出台账</button>
          <span class="psn-filter-sep"></span>
          <button type="button" class="btn sm" data-psn-hit-bulk="acknowledged">批量签收</button>
          <button type="button" class="btn sm" data-psn-hit-bulk="handled">批量处理</button>
          <button type="button" class="btn sm" data-psn-hit-bulk="dismissed">批量排除</button>
        </div>
        <div class="psn-note" id="psnHitMsg">正在读取命中…</div>
        <div id="psnHitList"></div>
      </div>

      <div class="psn-right">
        <div class="card">
          <div class="card-hd"><h3>一人一档</h3>
            <div class="psn-dossier-acts">
              <button type="button" class="btn sm" id="psnDossierPrint">打印</button>
            </div></div>
          <div class="card-bd" id="psnDetail"><div class="empty">选择左侧人员查看档案</div></div>
        </div>
      </div>
    </div>`;
  },

  /* ---------- 受害人群分析 ----------
     骨架：真实现 `live.js::loadVictimAnalysis`；⛔ 不写演示数据。 */
  victim_analysis() {
    return '<div class="va-page"><div class="empty">受害人群分析：正在载入…</div></div>';
  },

  /* ---------- 研判报告库 ---------- */
  reports(d) {
    const items = d.reports.map((r, i) => `
      <div class="report-item" data-rid="${i}">
        <div class="ico">▤</div>
        <div class="body"><div class="t">${r.title}</div><div class="m">${r.type} · ${r.time} · ${r.stat}</div></div>
        <button class="btn sm">查看</button>
      </div>`).join("");

    return `
    <div class="grid" style="grid-template-columns:1fr 1.4fr;align-items:start">
      <div class="card">
        <div class="card-hd"><h3>研判报告库</h3><span class="more">共 ${d.reports.length} 份</span></div>
        <div class="card-bd" style="padding:8px 18px">${items}</div>
      </div>
      <div class="card">
        <div class="card-hd"><h3 id="previewTitle">关于滨江区入室盗窃串并研判报告</h3><span class="tag hot">结论可溯源</span></div>
        <div class="card-bd doc-preview" id="previewBody">
          <h4>一、案件概况</h4>
          <p>2026 年 11 月 19 日至 23 日，滨江区西兴、长河、浦沿街道相继发生 5 起入室盗窃案，均为夜间撬锁进入，目标为现金与香烟。</p>
          <h4>二、串并依据</h4>
          <p>手法一致（撬锁，工具痕迹相似）；时空集中（滨江城区，夜间 22:00-03:00）；卡口轨迹吻合（浙A·8K22）；前科人员王某关联命中。</p>
          <h4>三、研判结论</h4>
          <p>5 起案件高度关联，建议串案侦查，同步布控车辆与手机号。置信度 0.87。</p>
          <p class="src-note">依据来源：警情 P001-P005 · 现场勘查记录 · 卡口轨迹 · 前科档案（11-23 10:20 生成）</p>
        </div>
      </div>
    </div>`;
  }
};

/* ---------- 图表 / 事件绑定 ---------- */
window.PACK.afterRender = {
  reports(container) {
    container.querySelectorAll(".report-item").forEach(item => {
      item.addEventListener("click", () => {
        const r = PACK.data.reports[+item.dataset.rid];
        container.querySelector("#previewTitle").textContent = r.title;
        container.querySelector("#previewBody").innerHTML =
          `<h4>摘要</h4><p>${r.stat}</p><p class="src-note">（演示：点击左侧报告切换预览）</p>`;
      });
    });
  }
};

// 🔴 不再在这里 init：入口可能是行业选择页，也可能要先注入 live.js。
//    由 boot.js 统一 `FW.init(window.PACK)`（见 index.html 顶部注释）。
