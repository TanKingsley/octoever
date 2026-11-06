/* 主应用 */

const { useState } = React;

const NAV_ITEMS = [
  { icon: "chat", label: "会话" },
  { icon: "todo", label: "待办" },
  { icon: "report", label: "报告", active: true },
  { icon: "file", label: "文件" },
  { icon: "org", label: "组织" }
];

function makeCfg(tpl) {
  return {
    slots: tpl.slots.map((s) => ({ ...s, metric: null, preview: false })),
    period: "每周一",
    time: "09:00",
    recipients: ["王启明", "李静", "张晨"],
    notify: true,
    tone: "标准"
  };
}

function TemplateCard({ tpl, active, onClick }) {
  return (
    <button type="button" className={`tpl${active ? " on" : ""}`} onClick={onClick} aria-pressed={active}>
      <div className="tpl-top">
        <span className="tpl-dot"></span>
        <span className="tpl-name">{tpl.name}</span>
      </div>
      <div className="tpl-meta">
        <span>{tpl.doc}</span>
        <span className="sep">·</span>
        <span className="mono">{tpl.ver}</span>
        <span className="sep">·</span>
        <span>{tpl.chapters.length} 章</span>
      </div>
      <div className="tpl-used">最近 {tpl.used}</div>
    </button>
  );
}

function App() {
  const tw = Object.assign({ primary: "#1E4E8C", density: "标准", rail: true }, window.TWEAK_DEFAULTS || {});
  const [t, setTweak] = useTweaks(tw);

  const [tab, setTab] = useState("templates");
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("all");
  const [activeId, setActiveId] = useState(TEMPLATES[0].id);
  const [configs, setConfigs] = useState(() =>
    Object.fromEntries(TEMPLATES.map((tp) => [tp.id, makeCfg(tp)]))
  );
  const [freeGen, setFreeGen] = useState(false);

  const tpl = TEMPLATES.find((x) => x.id === activeId) || TEMPLATES[0];
  const cfg = configs[tpl.id];

  const updateCfg = (patch) => setConfigs((prev) => ({ ...prev, [tpl.id]: { ...prev[tpl.id], ...patch } }));

  React.useEffect(() => {
    const r = document.documentElement;
    r.style.setProperty("--primary", t.primary);
    r.style.setProperty("--primary-050", `color-mix(in srgb, ${t.primary} 7%, #ffffff)`);
    r.style.setProperty("--primary-100", `color-mix(in srgb, ${t.primary} 13%, #ffffff)`);
    r.style.setProperty("--primary-200", `color-mix(in srgb, ${t.primary} 26%, #ffffff)`);
  }, [t.primary]);

  React.useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") setFreeGen(false); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const q = query.trim();
  const list = TEMPLATES.filter((x) => filter !== "gap" && (x.name.includes(q) || x.purpose.includes(q)));

  return (
    <div className="app" data-density={t.density === "紧凑" ? "compact" : "标准"}>
      <nav className="gnav" aria-label="全局导航">
        <button className="gnav-back" type="button" aria-label="返回">
          <Icon name="back" size={18} stroke={2} />
        </button>
        {NAV_ITEMS.slice(0, 3).map((it) => (
          <button key={it.label} className={`gnav-item${it.active ? " on" : ""}`} type="button" aria-label={it.label} title={it.label}>
            <Icon name={it.icon} size={19} />
          </button>
        ))}
        <div className="gnav-sep"></div>
        {NAV_ITEMS.slice(3).map((it) => (
          <button key={it.label} className="gnav-item" type="button" aria-label={it.label} title={it.label}>
            <Icon name={it.icon} size={19} />
          </button>
        ))}
        <div className="gnav-spacer"></div>
        <button className="gnav-item" type="button" aria-label="设置" title="设置"><Icon name="gear" size={19} /></button>
        <button className="gnav-item" type="button" aria-label="折叠导航" title="折叠导航"><Icon name="collapse" size={19} /></button>
      </nav>

      <div className="page">
        <header className="pagebar">
          <div className="pagebar-main">
            <div className="title-row">
              <h1 className="page-title">报告</h1>
              <Tag solid>模板由平台提供</Tag>
            </div>
            <p className="page-sub">
              模板决定骨架，绑定决定这份报告在本空间里取哪些数。产物落在<b>「文件」屏</b>与<b>「定期报告」会话</b>里；
              模板由平台提供，这里只能选、不能建。
            </p>
          </div>
          <div className="pagebar-actions">
            <button className="btn" type="button" onClick={() => setFreeGen(true)}>
              <Icon name="sparkle" size={14} />
              自由生成
            </button>
            <button className="btn icon" type="button" aria-label="刷新模板列表" title="刷新">
              <Icon name="refresh" size={15} />
            </button>
          </div>
        </header>

        <div className="tabs" role="tablist" aria-label="报告视图">
          <button className={`tab${tab === "templates" ? " on" : ""}`} type="button" role="tab" aria-selected={tab === "templates"} onClick={() => setTab("templates")}>
            模板库 <span className="count">6</span>
          </button>
          <button className={`tab${tab === "plans" ? " on" : ""}`} type="button" role="tab" aria-selected={tab === "plans"} onClick={() => setTab("plans")}>
            计划 <span className="count">3</span>
          </button>
          <button className={`tab${tab === "runs" ? " on" : ""}`} type="button" role="tab" aria-selected={tab === "runs"} onClick={() => setTab("runs")}>
            运行记录
          </button>
        </div>

        <div className={`workspace${tab === "templates" ? "" : " single"}`}>
          {tab === "templates" ? (
            <React.Fragment>
              <section className="card listcol">
                <div className="list-head">
                  <div className="searchbox">
                    <Icon name="search" size={14} />
                    <input
                      value={query}
                      onChange={(e) => setQuery(e.target.value)}
                      placeholder="搜索模板（名称 / 用途）"
                      aria-label="搜索模板"
                    />
                  </div>
                  <button className="wizard-btn" type="button">
                    <Icon name="plus" size={14} />
                    向导建报告
                  </button>
                </div>
                <div className="filters">
                  {[
                    ["all", "全部", 6],
                    ["ok", "可用", 6],
                    ["gap", "缺模块", 0]
                  ].map(([k, label, n]) => (
                    <button key={k} className={`filter${filter === k ? " on" : ""}`} type="button" onClick={() => setFilter(k)}>
                      {label} <b>{n}</b>
                    </button>
                  ))}
                </div>
                <div className="tplist">
                  {list.map((tp) => (
                    <TemplateCard key={tp.id} tpl={tp} active={tp.id === activeId} onClick={() => setActiveId(tp.id)} />
                  ))}
                  {list.length === 0 ? (
                    <div className="popempty">
                      {filter === "gap" ? "当前没有缺模块的模板" : "没有匹配的模板，换个词试试"}
                    </div>
                  ) : null}
                </div>
                <div className="list-foot">
                  <Icon name="layers" size={12} />
                  共 6 个模板 · 全部可用
                </div>
              </section>

              <ConfigPanel
                tpl={tpl}
                cfg={cfg}
                update={updateCfg}
                railOn={t.rail}
                onFreeGen={() => setFreeGen(true)}
              />
            </React.Fragment>
          ) : tab === "plans" ? (
            <PlansPage onNewPlan={() => setTab("templates")} />
          ) : (
            <RunsPage />
          )}
        </div>
      </div>

      {freeGen ? <FreeGenDrawer onClose={() => setFreeGen(false)} /> : null}

      <TweaksPanel title="风格">
        <TweakSection label="界面" />
        <TweakColor
          label="主色"
          value={t.primary}
          options={["#1E4E8C", "#1C5A63", "#3B3F72", "#5B3A2E"]}
          onChange={(v) => setTweak("primary", v)}
        />
        <TweakRadio
          label="密度"
          value={t.density}
          options={["标准", "紧凑"]}
          onChange={(v) => setTweak("density", v)}
        />
        <TweakToggle label="显示右辅栏" value={t.rail} onChange={(v) => setTweak("rail", v)} />
      </TweaksPanel>
    </div>
  );
}

ReactDOM.createRoot(document.getElementById("root")).render(<App />);
