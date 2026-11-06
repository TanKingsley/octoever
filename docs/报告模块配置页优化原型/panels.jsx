/* 自由生成抽屉 + 计划 / 运行记录页 */

const { useState } = React;

const AUDIENCES = ["局领导", "支队", "派出所", "跨部门专班"];
const RANGES = ["本周", "本月", "上季度", "自定义"];

function FreeGenDrawer({ onClose }) {
  const [aud, setAud] = useState("局领导");
  const [decision, setDecision] = useState("为周五的周例会判断本周是否需要调整巡防警力");
  const [range, setRange] = useState("本周");
  const [from, setFrom] = useState("2026-10-24");
  const [to, setTo] = useState("2026-10-30");
  const [prompt, setPrompt] = useState("");
  const [done, setDone] = useState(false);

  return (
    <React.Fragment>
      <div className="scrim" onClick={onClose}></div>
      <aside className="drawer" role="dialog" aria-modal="true" aria-label="自由生成报告">
        <div className="drawer-head">
          <span className="secicon" style={{ width: 30, height: 30, borderRadius: 8, marginTop: 2 }}>
            <Icon name="sparkle" size={16} />
          </span>
          <div style={{ flex: 1 }}>
            <h2>自由生成</h2>
            <p>不选模板，由 agent 按目标自行规划章节与取数。适合一次性、结构不确定的材料。</p>
          </div>
          <button className="iconbtn" type="button" onClick={onClose} aria-label="关闭">
            <Icon name="close" size={16} />
          </button>
        </div>

        <div className="drawer-body">
          <div className="hintbox">
            <Icon name="target" size={14} style={{ flex: "none", marginTop: 1, color: "var(--primary)" }} />
            <span>
              只填<b>最小目标卡</b>就够了：给谁看、为什么看、看哪段时间。剩下的章节规划与指标选择交给 agent，
              生成后仍会做数字核对。
            </span>
          </div>

          <div className="fgroup">
            <div className="flabel">给谁看 <span className="req">必填</span></div>
            <div className="chipline">
              {AUDIENCES.map((a) => (
                <button key={a} type="button" className={`fchip${aud === a ? " on" : ""}`} onClick={() => setAud(a)}>
                  {a}
                </button>
              ))}
            </div>
          </div>

          <div className="fgroup">
            <div className="flabel">支撑什么决策 <span className="req">必填</span></div>
            <textarea
              className="ftextarea"
              value={decision}
              onChange={(e) => setDecision(e.target.value)}
              placeholder="例：判断本月是否需要向重点区域加派警力"
            ></textarea>
            <div className="fhelp">一句话即可，agent 会据此决定章节重点。</div>
          </div>

          <div className="fgroup">
            <div className="flabel">时间范围</div>
            <div className="chipline" style={{ marginBottom: 7 }}>
              {RANGES.map((r) => (
                <button key={r} type="button" className={`fchip${range === r ? " on" : ""}`} onClick={() => setRange(r)}>
                  {r}
                </button>
              ))}
            </div>
            {range === "自定义" ? (
              <div className="daterow">
                <input className="finput" value={from} onChange={(e) => setFrom(e.target.value)} aria-label="开始日期" />
                <span className="to">至</span>
                <input className="finput" value={to} onChange={(e) => setTo(e.target.value)} aria-label="结束日期" />
              </div>
            ) : (
              <div className="fhelp">2026-10-24 至 2026-10-30 · 按自然周对齐</div>
            )}
          </div>

          <div className="fgroup">
            <div className="flabel">提示词 <span className="fhelp" style={{ fontWeight: 400 }}>可选</span></div>
            <textarea
              className="ftextarea"
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              placeholder="补充偏好，如「多放两张表，结论前置」"
              style={{ minHeight: 62 }}
            ></textarea>
          </div>

          {done ? (
            <div className="donebox">
              <div className="t">
                <Icon name="check" size={15} stroke={2} />
                已交给规划代理
              </div>
              <ul className="steps">
                <li><span className="n">1</span>解析目标卡，规划 4~6 个章节</li>
                <li><span className="n">2</span>自动挑选指标口径并试取数</li>
                <li><span className="n">3</span>生成草稿，数字核对后落到「文件」屏</li>
              </ul>
            </div>
          ) : null}
        </div>

        <div className="drawer-foot">
          <span style={{ fontSize: 11, color: "var(--ink-4)", lineHeight: 1.5 }}>
            自由生成不进入定期计划，<br />产物仍归档到「文件」屏
          </span>
          <div style={{ marginLeft: "auto", display: "flex", gap: 8 }}>
            <button className="btn" type="button" onClick={onClose}>取消</button>
            <button className="btn primary" type="button" onClick={() => setDone(true)} disabled={!decision.trim()}>
              <Icon name="sparkle" size={14} />
              交给规划代理
            </button>
          </div>
        </div>
      </aside>
    </React.Fragment>
  );
}

function StatRow({ items }) {
  return (
    <div className="statrow">
      {items.map((s) => (
        <div className="card stat" key={s.k}>
          <div className="k">{s.k}</div>
          <div className="v">{s.v}{s.unit ? <small>{s.unit}</small> : null}</div>
          <div className="s">{s.s}</div>
        </div>
      ))}
    </div>
  );
}

function RunsPage() {
  return (
    <div className="tablepage">
      <StatRow
        items={[
          { k: "近 30 天运行", v: "26", unit: "次", s: "成功 25 · 失败 1" },
          { k: "数字核对通过率", v: "96.2", unit: "%", s: "1 次不一致待复核" },
          { k: "平均生成耗时", v: "42", unit: "秒", s: "含取数与排版" },
          { k: "产物归档", v: "26", unit: "份", s: "全部落在「文件」屏" }
        ]}
      />
      <div className="card tablecard">
        <div className="tablehead">
          <h3>运行记录</h3>
          <span className="pill">最近 30 天</span>
          <div className="r">
            <button className="btn sm" type="button"><Icon name="refresh" size={12} />刷新</button>
          </div>
        </div>
        <div className="tablewrap">
          <table className="dt">
            <thead>
              <tr>
                <th style={{ width: 150 }}>时间</th>
                <th style={{ width: 170 }}>模板</th>
                <th>指标快照</th>
                <th style={{ width: 130 }}>数字核对</th>
                <th style={{ width: 220 }}>产物</th>
              </tr>
            </thead>
            <tbody>
              {RUNS.map((r) => (
                <tr key={r.time + r.out}>
                  <td className="mono">{r.time}</td>
                  <td className="strong">{r.tpl}</td>
                  <td>{r.snapshot}</td>
                  <td>
                    {r.check === "pass" ? (
                      <span className="pill ok"><Icon name="check" size={11} />通过</span>
                    ) : (
                      <span className="pill warn"><Icon name="warn" size={11} />不一致</span>
                    )}
                  </td>
                  <td>
                    <a className="filelink" href="#" onClick={(e) => e.preventDefault()}>
                      <Icon name="file" size={13} />
                      {r.out}
                    </a>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

function PlansPage({ onNewPlan }) {
  return (
    <div className="tablepage">
      <StatRow
        items={[
          { k: "运行中的计划", v: "2", unit: "个", s: "另有 1 个已暂停" },
          { k: "本周预计出报", v: "3", unit: "份", s: "最早 11月1日 09:00" },
          { k: "已绑定指标", v: "4", unit: "项", s: "2 个槽位待补" },
          { k: "收件人合计", v: "12", unit: "人", s: "含 3 个跨部门专班" }
        ]}
      />
      <div className="card tablecard">
        <div className="tablehead">
          <h3>定期计划</h3>
          <span className="pill">按下次运行排序</span>
          <div className="r">
            <button className="btn primary sm" type="button" onClick={onNewPlan}>
              <Icon name="plus" size={12} />新建计划
            </button>
          </div>
        </div>
        <div className="tablewrap">
          <table className="dt">
            <thead>
              <tr>
                <th>计划名称</th>
                <th style={{ width: 170 }}>模板</th>
                <th style={{ width: 140 }}>周期</th>
                <th style={{ width: 190 }}>下次运行</th>
                <th style={{ width: 120 }}>收件人</th>
                <th style={{ width: 100 }}>状态</th>
              </tr>
            </thead>
            <tbody>
              {PLANS.map((p) => (
                <tr key={p.name}>
                  <td className="strong">{p.name}</td>
                  <td>{p.tpl}</td>
                  <td className="mono">{p.cycle}</td>
                  <td>{p.next}</td>
                  <td>{p.to}</td>
                  <td>
                    {p.state === "运行中" ? (
                      <span className="pill ok"><span style={{ width: 5, height: 5, borderRadius: 4, background: "currentColor" }}></span>运行中</span>
                    ) : (
                      <span className="pill">已暂停</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

Object.assign(window, { FreeGenDrawer, RunsPage, PlansPage });
