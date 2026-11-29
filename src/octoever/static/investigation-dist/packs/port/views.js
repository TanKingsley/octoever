/* ============================================================
   港口行业包 —— 页面视图（五页）
   与公安版、金融版共用 framework/，页面模板结构一致、业务内容不同。
   ============================================================ */
window.PACK.pages = {
  /* ---------- 货运态势总览 ---------- */
  overview(d) {
    const kpis = d.kpi.map(k => `
      <div class="card kpi">
        <div class="label">${k.label}</div>
        <div class="value">${k.value}</div>
        <div class="delta ${k.dir}">${k.delta}</div>
      </div>`).join("");

    const types = d.typeDist.map(t => `
      <div style="margin-bottom:10px">
        <div style="display:flex;justify-content:space-between;font-size:12.5px;margin-bottom:4px">
          <span>${t.name}</span><span class="muted">${t.v}%</span></div>
        <div class="progress"><i style="width:${t.v}%"></i></div>
      </div>`).join("");

    const districts = d.district.map(x => `
      <tr><td>${x.name}</td><td>${x.count}</td>
      <td><span class="tag ${x.repeat > 18 ? "hot" : x.repeat > 12 ? "amber" : "green"}">命中 ${x.repeat}%</span></td></tr>`).join("");

    const alerts = d.alerts.map(a => `
      <div class="alert-item">
        <div class="src" style="background:var(--blue)">港</div>
        <div class="meta"><div class="t">${a.t}</div><div class="d">${a.d}</div></div>
        <div class="time"><span class="tag ${a.tag}">${a.time}</span></div>
      </div>`).join("");

    const srcs = d.sources.map(s => `
      <div class="src-row">
        <span class="dot ${s.ok ? "dot-ok" : ""}" style="${s.ok ? "" : "background:var(--amber)"}"></span>
        <span class="name">${s.name}</span><span class="vol">${s.vol}</span>
        ${s.ok ? '<span class="tag green">在线</span>' : '<span class="tag amber">接入中</span>'}
      </div>`).join("");

    return `
    <div class="grid cols-4" style="margin-bottom:16px">${kpis}</div>
    <div class="grid" style="grid-template-columns:2fr 1fr;margin-bottom:16px">
      <div class="card">
        <div class="card-hd"><h3>到港量与异常趋势</h3><div><span class="tag hot">到港量</span><span class="tag blue">异常申报</span><span class="tag green">布控命中</span></div></div>
        <div class="card-bd"><div class="trend-chart" id="trendChart"></div></div>
      </div>
      <div class="card">
        <div class="card-hd"><h3>实时预警流</h3><span class="more">全部</span></div>
        <div class="card-bd alert-list">${alerts}</div>
      </div>
    </div>
    <div class="grid" style="grid-template-columns:1fr 1fr 1fr">
      <div class="card">
        <div class="card-hd"><h3>异常申报类型构成</h3></div>
        <div class="card-bd">${types}</div>
      </div>
      <div class="card">
        <div class="card-hd"><h3>航线风险命中分布</h3></div>
        <div class="card-bd" style="padding:8px 10px">
          <table class="tbl"><thead><tr><th>航线</th><th>申报量</th><th>异常占比</th></tr></thead>
          <tbody>${districts}</tbody></table>
        </div>
      </div>
      <div class="card">
        <div class="card-hd"><h3>口岸数据源接入</h3><span class="more">5/6</span></div>
        <div class="card-bd">${srcs}</div>
      </div>
    </div>`;
  },

  /* ---------- 研判图谱（原「研判工作台」，2026-11-29 与公安包对齐改名） ---------- */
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
        <div class="card-hd"><h3>单证关联图谱 · 企业/货物/船舶/航线</h3><span class="more">展开 / 探查</span></div>
        <div class="wb-scroll" style="padding:0"><div class="graph-stage" id="graphStage"></div></div>
      </div>
      <div class="card wb-pane wb-right">
        <div class="card-hd"><h3>智能研判结论</h3><button class="btn primary sm" id="btnReport">生成报告</button></div>
        <div class="wb-scroll">
          <div class="concl">
            <div class="verdict">高度疑似：3 企业 + 1 船舶构成低报串通链路</div>
            <div>置信度 <span class="conf high">0.85</span>（高）</div>
            <div class="muted" style="margin-top:4px">价格偏离 + 实控人关联 + 航线集中 + 连续航次</div>
          </div>
          <div style="font-size:12.5px;color:var(--ink-2);margin-bottom:6px">可溯源依据</div>
          <div class="evidence-ref"><span class="ok">✓</span> 三企业申报单价 4.2-4.5 元/kg，同期同类 7.3 元/kg</div>
          <div class="evidence-ref"><span class="ok">✓</span> 三企业工商关联同一实控人，疑似分工申报</div>
          <div class="evidence-ref"><span class="ok">✓</span> 远洋** 连续 3 航次承运同品名，航线集中</div>
          <div style="font-size:12.5px;color:var(--ink-2);margin:14px 0 6px">申报异常时间轴</div>
          <ul class="timeline">${tl}</ul>
          <div style="margin-top:8px">
            <button class="btn sm">建议：布控查验</button>
            <button class="btn sm">建议：单证复核</button>
            <button class="btn sm">建议：价格重估</button>
          </div>
        </div>
      </div>
    </div>`;
  },

  /* ---------- 异常货物与风险聚类 ---------- */
  clusters(d) {
    const chains = d.chains.map((c, i) => `
      <div class="cluster-item ${i === 0 ? "selected" : ""}">
        <div class="top"><span class="name">${c.name}</span>
          <span class="tag ${c.status === "已确认" ? "green" : "hot"}">${c.status} · 置信 ${Math.round(c.conf * 100)}%</span></div>
        <div class="dims">${c.dims.map(x => `<span>${x[0]} <b>${x[1]}</b></span>`).join("")}<span>关联 <b>${c.count} 节点</b></span></div>
        <div style="font-size:12px;color:var(--ink-3)">综合相似度 ${(c.sim * 100).toFixed(0)}%<span class="sim-bar"><i style="width:${c.sim * 100}%"></i></span></div>
        <div class="actions"><button class="btn sm primary">确认布控</button><button class="btn sm">转待核</button><button class="btn sm">排除</button></div>
      </div>`).join("");

    const rows = d.chainMembers.map(m => `
      <tr><td>${m.id}</td><td>${m.time}</td><td>${m.from}</td><td>${m.to}</td><td>${m.amt}</td>
      <td><span class="conf ${m.sim > 0.85 ? "high" : m.sim > 0.8 ? "mid" : "low"}">${(m.sim * 100).toFixed(0)}%</span></td></tr>`).join("");

    const weights = d.chainWeights.map(w => `
      <div style="margin-bottom:10px"><div style="font-size:12px;margin-bottom:4px">${w.name} ${w.pct}%</div>
      <div class="progress"><i style="width:${w.pct}%"></i></div></div>`).join("");

    return `
    <div class="topic-grid">
      <div>
        <div class="card" style="margin-bottom:16px">
          <div class="card-hd"><h3>异常货物风险聚类</h3><span class="more">关联聚类算法</span></div>
          <div class="card-bd">${chains}</div>
        </div>
      </div>
      <div class="right-col">
        <div class="card">
          <div class="card-hd"><h3>簇 C-011 关联明细</h3><span class="tag hot">5 条</span></div>
          <div class="card-bd" style="padding:8px 10px">
            <table class="tbl"><thead><tr><th>编号</th><th>时间</th><th>来源</th><th>去向</th><th>货量</th><th>相似度</th></tr></thead>
            <tbody>${rows}</tbody></table>
          </div>
        </div>
        <div class="card">
          <div class="card-hd"><h3>风险特征权重</h3><span class="more">可调</span></div>
          <div class="card-bd">${weights}<div class="muted" style="margin-top:8px">权重按监管口径可配置</div></div>
        </div>
      </div>
    </div>`;
  },

  /* ---------- 重点企业与航线画像 ---------- */
  entities(d) {
    const rows = d.accounts.map(p => `
      <tr><td><strong>${p.name}</strong></td>
      <td><span class="conf ${p.risk > 75 ? "high" : p.risk > 55 ? "mid" : "low"}">${p.risk}</span></td>
      <td>${p.crimes}</td><td>${p.hits}</td><td>${p.cases}</td>
      <td><button class="btn sm primary">布控</button></td></tr>`).join("");

    const measures = d.controlMeasures.map(m => `
      <label style="display:flex;gap:8px;align-items:center;padding:7px 0;font-size:13px;cursor:pointer">
        <input type="checkbox" checked> ${m}
      </label>`).join("");

    return `
    <div class="grid" style="grid-template-columns:1fr 1.5fr;align-items:start">
      <div class="card">
        <div class="card-hd"><h3>重点企业 / 船舶风险画像</h3><span class="more">风险分模型</span></div>
        <div class="card-bd" style="padding:8px 10px">
          <table class="tbl"><thead><tr><th>对象</th><th>风险分</th><th>特征</th><th>最近命中</th><th>关联</th><th></th></tr></thead>
          <tbody>${rows}</tbody></table>
        </div>
      </div>
      <div class="grid" style="grid-template-columns:1fr 1fr;align-items:start">
        <div class="card">
          <div class="card-hd"><h3>布控措施（企业 A）</h3></div>
          <div class="card-bd">${measures}
            <div style="margin-top:10px"><button class="btn primary sm">提交布控</button></div>
          </div>
        </div>
        <div class="card">
          <div class="card-hd"><h3>申报异常事件流</h3></div>
          <div class="card-bd">
            <ul class="timeline">
              <li><div class="when">11-23 13:40</div><div class="what">远洋** 第 3 航次同品名 · 聚类预警</div></li>
              <li><div class="when">11-23 11:20</div><div class="what">企业 C 关联实控人识别</div></li>
              <li><div class="when">11-23 10:05</div><div class="what">舱单 HS***882 品名不符触发比对</div></li>
              <li><div class="when">11-23 09:12</div><div class="what">企业 A 申报 高密度聚乙烯 80 吨</div></li>
            </ul>
          </div>
        </div>
      </div>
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
        <div class="card-hd"><h3 id="previewTitle">高密度聚乙烯低报风险研判</h3><span class="tag hot">结论可溯源</span></div>
        <div class="card-bd doc-preview" id="previewBody">
          <h4>一、线索概况</h4>
          <p>2026 年 11 月 23 日，申报企业 A/B/C 先后申报高密度聚乙烯，申报单价 4.2-4.5 元/kg，同期同类货市场价 7.3 元/kg，偏离 42%；三企业工商关联同一实控人。</p>
          <h4>二、风险特征</h4>
          <p>价格偏离申报；实控人关联疑似分工申报；远洋** 连续 3 航次承运同品名，航线集中特征明显。</p>
          <h4>三、研判结论</h4>
          <p>高度疑似低报价格串通申报，建议布控查验并单证复核。置信度 0.85。</p>
          <p class="src-note">依据来源：舱单申报 D001-D005 · 报关单 · 船舶动态 AIS（11-23 10:20 生成）</p>
        </div>
      </div>
    </div>`;
  }
};

/* ---------- 图表 / 事件绑定 ---------- */
window.PACK.afterRender = {
  overview(container) {
    FW.lineChart(container.querySelector("#trendChart"), {
      labels: PACK.data.trend.labels,
      series: PACK.data.trend.series,
      colors: ["--blue", "--red", "--green"]
    });
  },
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
