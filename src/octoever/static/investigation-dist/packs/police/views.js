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

  /* ---------- 重点人员与布控 ---------- */
  /* 🔴 整页空态（2026-11-28）。这里原来是一屏假人口：王某 · 风险分 87 · 车牌浙A·8K22 ·
     卡口 K2 命中 …… 全部是编的。仓里**没有人员对象库**、没有布控措施表、没有卡口/基站事件表，
     也没有 `/persons` 这类读端点（见 `docs/police-wiring-map.md` §1.11：这是**产品缺口**，
     不是接口欠账）。人员数据是"一按就露馅"的类型 —— 名字/车牌都像真的，用户会当成真的。
     ⇒ 宁可整页说清楚缺什么，⛔ 不要把假数据换一版更好看的。
     ⚠️ `data.js` 的 `persons` / `controlMeasures` 两键已随之删除：留着就是下一次"顺手接回来"的入口。 */
  persons() {
    const gap = (title, more, why) => `
      <div class="card">
        <div class="card-hd"><h3>${title}</h3><span class="more">${more}</span></div>
        <div class="card-bd"><div class="empty">${why}</div></div>
      </div>`;

    return `
    <div class="card" style="margin-bottom:16px">
      <div class="card-hd"><h3>重点人员与布控</h3><span class="more">本空间未接入对象库</span></div>
      <div class="card-bd">
        <div class="empty" style="padding:28px 20px">
          这一页<b>没有数据来源</b>，所以整页是空的。<br>
          本产品目前没有「重点人员库」这类对象表，也没有布控措施与触网（卡口/基站）事件表 ——
          这不是取数失败，换个账号、刷新、重启都不会有。<br>
          <span class="muted">原型里的「王某 风险分 87 · 车牌浙A·8K22 · 卡口 K2 命中」都是编的示例，已撤下。</span>
        </div>
        <div style="display:flex;gap:10px;flex-wrap:wrap;justify-content:center;padding:0 20px 24px">
          <a class="btn" href="#graph" style="text-decoration:none">先跑一次研判 →</a>
          <a class="btn" href="#clusters" style="text-decoration:none">看待处置的串并簇 →</a>
        </div>
      </div>
    </div>
    <div class="grid" style="grid-template-columns:1fr 1fr 1fr">
      ${gap("人员画像", "无对象库",
        "没有重点人员表 ⇒ 风险分、前科、最近触网次数都没有可算的列。")}
      ${gap("布控措施", "无措施表",
        "没有「谁在什么时候对谁下了哪种措施」的表，也没有下发/撤销端点。")}
      ${gap("触网事件流", "无事件表",
        "卡口过车、基站定位这类事件不在本库里；要接得先有采集侧写入。")}
    </div>
    <div style="margin-top:16px;padding:12px 14px;border-left:3px solid var(--accent);
                background:var(--accent-soft);border-radius:8px;font-size:12.5px;line-height:1.75;
                color:var(--ink-2)">
      补这一页要动的是<b>数据模型</b>（人员对象表 + 措施表 + 事件表）与采集侧写入，
      不是前端接一个接口的事。在那之前，这一页保持空态 ——
      研判本身仍可用：<a href="#graph">研判图谱</a>能按案件真跑一次图谱，
      <a href="#clusters">串并</a>能看到已处置的簇。
    </div>`;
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
        <div class="card-hd"><h3 id="previewTitle">关于滨江区入室盗窃串并案研判报告</h3><span class="tag hot">结论可溯源</span></div>
        <div class="card-bd doc-preview" id="previewBody">
          <h4>一、案件概况</h4>
          <p>2026 年 11 月 19 日至 23 日，滨江区西兴、长河、浦沿街道相继发生 5 起入室盗窃案，均为夜间撬锁进入，目标为现金与香烟。</p>
          <h4>二、串并依据</h4>
          <p>手法一致（撬锁，工具痕迹相似）；时空集中（滨江城区，夜间 22:00-03:00）；卡口轨迹吻合（浙A·8K22）；前科人员王某关联命中。</p>
          <h4>三、研判结论</h4>
          <p>5 起案件高度关联，建议并案侦查，同步布控车辆与手机号。置信度 0.87。</p>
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
