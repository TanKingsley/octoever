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
     🔴 骨架：实现在 `live.js::loadGraphPage`（要复用那边的工作台画图与流式读取）。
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

  /* ---------- 研判工作台 ---------- */
  workbench(d) {
    const ev = d.evidence.map((e, i) => `
      <div class="evidence-item" data-ev="${i}">
        <div class="t">${e.t}</div><div class="d">${e.d}</div>
      </div>`).join("");
    const tl = d.timeline.map(t => `
      <li><div class="when">${t.when}</div><div class="what">${t.what}</div></li>`).join("");

    return `
    <div class="workbench">
      <div class="card wb-pane">
        <div class="card-hd"><h3>线索入池</h3><span class="tag hot" id="evCount">已选 0</span></div>
        <div class="wb-scroll">${ev}</div>
      </div>
      <div class="card wb-pane">
        <div class="card-hd"><h3>关联图谱 · 人车机现场</h3><span class="more">展开 / 探查</span></div>
        <div class="wb-scroll" style="padding:0"><div class="graph-stage" id="graphStage"></div></div>
      </div>
      <div class="card wb-pane wb-right">
        <div class="card-hd"><h3>智能研判结论</h3><button class="btn primary sm" id="btnReport">生成报告</button></div>
        <div class="wb-scroll">
          <div class="concl">
            <div class="verdict">高度关联：2 起盗窃疑似同一人作案</div>
            <div>置信度 <span class="conf high">0.87</span>（高）</div>
            <div class="muted" style="margin-top:4px">勘查手法一致 + 卡口轨迹吻合 + 前科关联</div>
          </div>
          <div style="font-size:12.5px;color:var(--ink-2);margin-bottom:6px">可溯源依据</div>
          <div class="evidence-ref"><span class="ok">✓</span> 两案均为撬锁入室，工具痕迹相似</div>
          <div class="evidence-ref"><span class="ok">✓</span> 卡口 K2 在两次案发时段均捕获浙A·8K22</div>
          <div class="evidence-ref"><span class="ok">✓</span> 前科人员王某与该车牌存在关联</div>
          <div style="font-size:12.5px;color:var(--ink-2);margin:14px 0 6px">案件时间轴</div>
          <ul class="timeline">${tl}</ul>
          <div style="margin-top:8px">
            <button class="btn sm">建议：并案侦查</button>
            <button class="btn sm">建议：车辆布控</button>
            <button class="btn sm">建议：手机监测</button>
          </div>
        </div>
      </div>
    </div>`;
  },

  /* ---------- 重复警情与串并 ---------- */
  clusters(d) {
    const clusters = d.clusters.map((c, i) => `
      <div class="cluster-item ${i === 0 ? "selected" : ""}">
        <div class="top"><span class="name">${c.name}</span>
          <span class="tag ${c.status === "已确认" ? "green" : c.status === "已排除" ? "red" : "hot"}">${c.status} · 置信 ${Math.round(c.conf * 100)}%</span></div>
        <div class="dims">${c.dims.map(x => `<span>${x[0]} <b>${x[1]}</b></span>`).join("")}<span>涉及 <b>${c.count} 起</b></span></div>
        <div style="font-size:12px;color:var(--ink-3)">综合相似度 ${(c.sim * 100).toFixed(0)}%<span class="sim-bar"><i style="width:${c.sim * 100}%"></i></span></div>
        <div class="actions"><button class="btn sm primary">确认并案</button><button class="btn sm">转待核</button><button class="btn sm">排除</button></div>
      </div>`).join("");

    const rows = d.clusterMembers.map(m => `
      <tr><td>${m.id}</td><td>${m.time}</td><td>${m.place}</td><td>${m.method}</td><td>${m.target}</td>
      <td><span class="conf ${m.sim > 0.8 ? "high" : m.sim > 0.7 ? "mid" : "low"}">${(m.sim * 100).toFixed(0)}%</span></td></tr>`).join("");

    const weights = d.clusterWeights.map(w => `
      <div style="margin-bottom:10px"><div style="font-size:12px;margin-bottom:4px">${w.name} ${w.pct}%</div>
      <div class="progress"><i style="width:${w.pct}%"></i></div></div>`).join("");

    return `
    <div class="topic-grid">
      <div>
        <div class="card" style="margin-bottom:16px">
          <div class="card-hd"><h3>重复警情聚类 · 串并研判</h3><span class="more">相似度引擎</span></div>
          <div class="card-bd">${clusters}</div>
        </div>
      </div>
      <div class="right-col">
        <div class="card">
          <div class="card-hd"><h3>簇 C-021 成员明细</h3><span class="tag hot">5 起</span></div>
          <div class="card-bd" style="padding:8px 10px">
            <table class="tbl"><thead><tr><th>编号</th><th>时间</th><th>地点</th><th>手法</th><th>目标</th><th>相似度</th></tr></thead>
            <tbody>${rows}</tbody></table>
          </div>
        </div>
        <div class="card">
          <div class="card-hd"><h3>串并依据 · 四维权重</h3><span class="more">可调</span></div>
          <div class="card-bd">${weights}<div class="muted" style="margin-top:8px">权重按辖区/时期可配置</div></div>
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
          <a class="btn" href="#workbench" style="text-decoration:none">先跑一次研判 →</a>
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
      研判本身仍可用：<a href="#workbench">工作台</a>能按案件真跑一次图谱，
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
  workbench(container) {
    FW.graph(container.querySelector("#graphStage"), PACK.data.graph);
    let selected = new Set();
    container.querySelectorAll(".evidence-item").forEach(el => {
      el.addEventListener("click", () => {
        const i = +el.dataset.ev;
        if (selected.has(i)) { selected.delete(i); el.classList.remove("selected"); }
        else { selected.add(i); el.classList.add("selected"); }
        container.querySelector("#evCount").textContent = `已选 ${selected.size}`;
      });
    });
    container.querySelector("#btnReport").addEventListener("click", () => {
      alert("已生成研判报告草稿 → 报告库（演示）");
    });
  },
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
