/* 配置区：模板信息头 + 主列表单 + 右辅栏 + 操作栏 */

const { useState } = React;

const PERIODS = ["每日", "每周一", "每月 1 号", "自定义"];
const TIMES = ["08:00", "09:00", "18:00"];
const TONES = [
  { key: "标准", d: "按模板出厂措辞，平实陈述" },
  { key: "简明", d: "压缩到结论与关键数字" },
  { key: "详实", d: "补充口径与背景说明" }
];

function metricRowCount(metric) {
  let h = 0;
  for (const c of metric.id) h += c.charCodeAt(0);
  return 900 + (h % 9) * 137;
}

function nextRunText(period, time) {
  if (period === "每周一") return `11月2日（周一）${time}`;
  if (period === "每月 1 号") return `11月1日（周日）${time}`;
  if (period === "每日") return `10月31日（周六）${time}`;
  return "待定 · 保存后按自定义规则计算";
}

function MetricPicker({ onPick, onClose }) {
  const [q, setQ] = useState("");
  const list = METRICS.filter(
    (m) => m.name.includes(q.trim()) || m.def.includes(q.trim())
  );
  return (
    <React.Fragment>
      <div className="scrim-inline" onClick={onClose}></div>
      <div className="popover" role="listbox" aria-label="选择指标">
        <div className="popover-search">
          <Icon name="search" size={14} />
          <input
            autoFocus
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="搜索指标名称或口径"
            aria-label="搜索指标"
          />
          {q ? (
            <button className="iconbtn" type="button" onClick={() => setQ("")} aria-label="清空搜索">
              <Icon name="close" size={13} />
            </button>
          ) : null}
        </div>
        <div className="poplist">
          {list.map((m) => (
            <button key={m.id} className="popitem" type="button" onClick={() => onPick(m)} role="option" aria-selected="false">
              <div style={{ minWidth: 0, flex: 1 }}>
                <div className="pname">
                  {m.name}
                  <span className="pdef mono" style={{ fontSize: 10 }}>{m.owner}</span>
                </div>
                <div className="pdef">{m.def}</div>
              </div>
              <span className="vchip pver">{m.ver}</span>
            </button>
          ))}
          {list.length === 0 ? <div className="popempty">没有匹配的指标，换个词试试</div> : null}
        </div>
        <div className="pop-foot">
          <Icon name="db" size={12} />
          指标字典 · 共 {METRICS.length} 项 · 口径版本随取数时点固化
        </div>
      </div>
    </React.Fragment>
  );
}

function Slot({ slot, index, onChange, onRemove, canRemove }) {
  const [open, setOpen] = useState(false);
  const bound = !!slot.metric;
  const previewOn = !!(slot.preview && bound);
  const rows = bound ? metricRowCount(slot.metric) : 0;
  let off = 0;
  if (bound) for (const c of slot.metric.id) off += c.charCodeAt(0);
  off = off % 60;

  return (
    <div className={`slot ${bound ? "filled" : "empty"}`}>
      <div className="slot-head">
        <span className="slot-label">{slot.label}</span>
        <Tag tone={slot.required ? "primary" : "neutral"}>{slot.required ? "必填" : "可选"}</Tag>
        <div className="slot-head-right">
          {bound ? (
            <button className="btn sm" type="button" onClick={() => onChange({ preview: !slot.preview })}>
              <Icon name="play" size={12} />
              {previewOn ? "收起预览" : "试取数"}
            </button>
          ) : null}
          {canRemove ? (
            <button className="iconbtn danger" type="button" onClick={onRemove} aria-label="移除该槽位">
              <Icon name="close" size={13} />
            </button>
          ) : null}
        </div>
      </div>

      {!bound ? (
        <div className="popwrap">
          <button className="selector" type="button" onClick={() => setOpen(!open)} aria-expanded={open}>
            <Icon name="search" size={14} />
            从指标字典选择…
            <span className="kbd">点选绑定</span>
          </button>
          {open ? (
            <MetricPicker
              onClose={() => setOpen(false)}
              onPick={(m) => {
                onChange({ metric: m, preview: false });
                setOpen(false);
              }}
            />
          ) : null}
        </div>
      ) : (
        <React.Fragment>
          <div className="metriccard">
            <span style={{ color: "var(--ok)", display: "flex", flex: "none" }}>
              <Icon name="check" size={15} stroke={2} />
            </span>
            <div className="col">
              <div className="name">
                {slot.metric.name}
                <span className="vchip" style={{ marginLeft: 7 }}>{slot.metric.ver}</span>
              </div>
              <div className="def">{slot.metric.def}</div>
            </div>
            <span className="owner">
              <Avatar name={slot.metric.owner} idx={index + 1} size={20} />
              {slot.metric.owner}
            </span>
            <button className="iconbtn" type="button" onClick={() => onChange({ metric: null, preview: false })} aria-label="移除已绑定指标">
              <Icon name="close" size={13} />
            </button>
          </div>

          {previewOn ? (
            <div className="preview">
              <div className="preview-head">
                <span className="dotok"></span>
                <span className="t">取数成功</span>
                <span style={{ color: "var(--ink-4)" }}>· 口径 {slot.metric.ver} 已锁定</span>
              </div>
              <div className="preview-meta">
                <span>返回 <b>{rows.toLocaleString()}</b> 行</span>
                <span>时间窗 <b>2026-10-01 ~ 10-29</b></span>
                <span>耗时 <b>1.2s</b></span>
              </div>
              <table className="minitable">
                <thead>
                  <tr>
                    <th>区划</th>
                    <th className="num">案件数</th>
                    <th className="num">同比</th>
                  </tr>
                </thead>
                <tbody>
                  {PREVIEW_ROWS.map((r, i) => (
                    <tr key={r.area}>
                      <td>{r.area}</td>
                      <td className="num">{(r.v + off + i * 3).toLocaleString()}</td>
                      <td className="num">{r.yoy}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </React.Fragment>
      )}
    </div>
  );
}

function ConfigPanel({ tpl, cfg, update, onFreeGen, railOn }) {
  const [toast, setToast] = useState("");
  React.useEffect(() => {
    if (!toast) return undefined;
    const id = setTimeout(() => setToast(""), 2600);
    return () => clearTimeout(id);
  }, [toast]);

  const boundRequired = cfg.slots.filter((s) => s.required && s.metric).length;
  const totalRequired = cfg.slots.filter((s) => s.required).length;
  const boundAll = cfg.slots.filter((s) => s.metric).length;

  const updateSlot = (key, patch) =>
    update({ slots: cfg.slots.map((s) => (s.key === key ? { ...s, ...patch } : s)) });

  const addSlot = () =>
    update({
      slots: [
        ...cfg.slots,
        { key: "extra" + Date.now(), label: "分项 · 追加指标", required: false, metric: null, preview: false }
      ]
    });

  const removeSlot = (key) => update({ slots: cfg.slots.filter((s) => s.key !== key) });

  const slotLabel = (key) => {
    const s = cfg.slots.find((x) => x.key === key);
    return s ? s.label : "—";
  };
  const slotBound = (key) => {
    const s = cfg.slots.find((x) => x.key === key);
    return !!(s && s.metric);
  };

  return (
    <section className="configcol">
      <div className="confscroll">
        <div className="card confhead">
            <div className="confhead-main">
              <div className="crumb">
                <span className="code mono">{tpl.code}</span>
                <span>·</span>
                <span className="mono">{tpl.ver}</span>
                <span>·</span>
                <span>平台模板</span>
              </div>
              <div className="conf-title-row">
                <h2 className="conf-title">{tpl.name}</h2>
                <Tag>{tpl.doc}</Tag>
                <Tag>{tpl.chapters.length} 章</Tag>
                <Tag primary>{tpl.style}</Tag>
              </div>
              <p className="conf-purpose">{tpl.purpose}</p>
              <div className="meta-chips">
                <span className="restored">
                  <Icon name="clock" size={12} />
                  已恢复上次未保存的填写
                </span>
                <span style={{ color: "#cbd7e4" }}>·</span>
                <span className="restored">
                  <Icon name="layers" size={12} />
                  结构：出厂结构（不可编辑）
                </span>
                <span style={{ color: "#cbd7e4" }}>·</span>
                <span className="restored">最近 {tpl.used}</span>
              </div>
            </div>
            <button className="btn ghost conf-collapse" type="button" onClick={onFreeGen}>
              <Icon name="sparkle" size={14} />
              自由生成
            </button>
        </div>

        <div className={`confgrid${railOn ? "" : " no-rail"}`}>
            <div className="maincol">
              {/* 绑定指标槽位 */}
              <div className="card sec">
                <div className="sechead">
                  <span className="secicon"><Icon name="target" size={14} /></span>
                  <span className="sectitle">绑定指标槽位</span>
                  <span className="secmeta">
                    <span className={`tag ${boundRequired === totalRequired ? "tag-ok" : ""}`}>
                      {boundAll}/{cfg.slots.length} 已绑定
                    </span>
                  </span>
                </div>
                <p className="secdesc">
                  槽位决定这份报告在本空间里取哪些数。留空则报告显示「⚠️ 缺数据」，不写 0。
                </p>
                <div className="secbody">
                  {cfg.slots.map((s, i) => (
                    <Slot
                      key={s.key}
                      slot={s}
                      index={i}
                      canRemove={s.key.startsWith("extra")}
                      onChange={(patch) => updateSlot(s.key, patch)}
                      onRemove={() => removeSlot(s.key)}
                    />
                  ))}
                  <button className="btn dashed sm" type="button" onClick={addSlot} style={{ marginTop: 2 }}>
                    <Icon name="plus" size={13} />
                    添加分项指标
                  </button>
                </div>
              </div>

              {/* 周期与收件人 */}
              <div className="card sec">
                <div className="sechead">
                  <span className="secicon"><Icon name="calendar" size={14} /></span>
                  <span className="sectitle">周期与收件人</span>
                  <span className="secmeta">
                    {cfg.period === "自定义" ? "未设周期" : `${cfg.period} ${cfg.time}`} · {cfg.recipients.length} 位收件人
                  </span>
                </div>
                <div className="secbody">
                  <div className="field-label">运行周期</div>
                  <div className="period-row">
                    {PERIODS.map((p) => (
                      <button
                        key={p}
                        type="button"
                        className={`pchip${cfg.period === p ? " on" : ""}`}
                        onClick={() => update({ period: p })}
                      >
                        {p}
                      </button>
                    ))}
                    <span style={{ width: 6 }}></span>
                    <Icon name="clock" size={14} style={{ color: "var(--ink-4)" }} />
                    <select
                      className="timepick"
                      value={cfg.time}
                      onChange={(e) => update({ time: e.target.value })}
                      aria-label="运行时刻"
                    >
                      {TIMES.map((t) => <option key={t} value={t}>{t}</option>)}
                    </select>
                  </div>

                  <div className="nextrun">
                    <Icon name="clock" size={14} />
                    <span className="lbl">下次运行</span>
                    <b>{nextRunText(cfg.period, cfg.time)}</b>
                    <span style={{ marginLeft: "auto", color: "var(--ink-4)", fontSize: 11 }}>
                      产物落入「文件」屏
                    </span>
                  </div>

                  <div className="split-line"></div>

                  <div className="field-label">
                    收件人 <span className="hint">推送到会话卡片，同时归档到文件屏</span>
                  </div>
                  <div className="recips">
                    <div className="avatars">
                      {cfg.recipients.map((n, i) => <Avatar key={n} name={n} idx={i} />)}
                    </div>
                    <button
                      className="add-recip"
                      type="button"
                      aria-label="添加收件人"
                      onClick={() =>
                        update({
                          recipients: [...cfg.recipients, ["周涛", "何平", "陈晓", "赵敏"][cfg.recipients.length % 4]]
                        })
                      }
                    >
                      <Icon name="plus" size={13} />
                    </button>
                    <span style={{ fontSize: 11.5, color: "var(--ink-4)", marginLeft: 4 }}>
                      {cfg.recipients.length ? `${cfg.recipients.length} 位` : "尚未添加"}
                    </span>
                  </div>
                  <div className="channel-note">
                    <span>渠道</span>
                    <span className="ch"><Icon name="chat" size={11} />会话卡片</span>
                    <span className="ch"><Icon name="file" size={11} />文件屏</span>
                  </div>

                  <div className="split-line"></div>

                  <div className="switchrow">
                    <span className="right" style={{ marginLeft: 0 }}>
                      <span className="t">失败时通知</span>
                      <span className="s">取数失败或核对不一致时，给创建者发一条会话提醒</span>
                    </span>
                    <span style={{ marginLeft: "auto" }}>
                      <Switch checked={cfg.notify} onChange={(v) => update({ notify: v })} label="失败时通知" />
                    </span>
                  </div>
                </div>
              </div>

              {/* 叙述文风 */}
              <div className="card sec">
                <div className="sechead">
                  <span className="secicon"><Icon name="report" size={14} /></span>
                  <span className="sectitle">叙述文风</span>
                  <span className="secmeta">{cfg.tone}</span>
                </div>
                <div className="secbody">
                  <div className="tone-grid">
                    {TONES.map((t) => (
                      <button
                        key={t.key}
                        type="button"
                        className={`tone${cfg.tone === t.key ? " on" : ""}`}
                        onClick={() => update({ tone: t.key })}
                      >
                        <div className="tn">
                          {t.key}
                          {t.key === "标准" ? <span style={{ fontSize: 10, color: "var(--ink-4)" }}>默认</span> : null}
                        </div>
                        <div className="td">{t.d}</div>
                      </button>
                    ))}
                  </div>
                  <div className="tone-note">只影响叙述措辞，不影响数字与结论。</div>
                </div>
              </div>
            </div>

            {/* 右辅栏 */}
            <aside className="railcol" style={{ display: railOn ? "flex" : "none" }}>
              <div className="card railcard">
                <div className="railhead">
                  <Icon name="layers" size={14} style={{ color: "var(--primary)" }} />
                  <span className="railtitle">模板结构</span>
                  <span className="railmeta">出厂 · 不可编辑</span>
                </div>
                <div className="railsub">每章消费的槽位，绑定后才会填数</div>
                <div className="outline">
                  {tpl.chapters.map((c) => (
                    <div className="oitem" key={c.no}>
                      <span className="ono mono">{c.no}</span>
                      <div style={{ minWidth: 0, flex: 1 }}>
                        <div className="otitle">{c.title}</div>
                        <div className="ochips">
                          {c.need.map((k) => (
                            <span key={k} className={`oslot ${slotBound(k) ? "bound" : ""}`} title={slotLabel(k)}>
                              <span className="d"></span>
                              {slotLabel(k)}
                            </span>
                          ))}
                          {c.need.length === 0 ? <span className="oslot none">无需指标 · 文字章节</span> : null}
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              <div className="card railcard">
                <div className="railhead">
                  <Icon name="report" size={14} style={{ color: "var(--primary)" }} />
                  <span className="railtitle">配置摘要</span>
                </div>
                <div style={{ marginTop: 8 }}>
                  <div className="sumrow">
                    <span className="k">模板</span>
                    <span className="v"><b>{tpl.name}</b> · {tpl.ver}</span>
                  </div>
                  <div className="sumrow">
                    <span className="k">指标</span>
                    <span className="v">
                      {cfg.slots.filter((s) => s.metric).length
                        ? cfg.slots.filter((s) => s.metric).map((s) => s.metric.name).join("、")
                        : "尚未绑定"}
                    </span>
                  </div>
                  <div className="sumrow">
                    <span className="k">周期</span>
                    <span className="v">
                      {cfg.period === "自定义" ? "未设" : `${cfg.period} · ${cfg.time}`} · {cfg.recipients.length} 位收件人
                    </span>
                  </div>
                  <div className="sumrow">
                    <span className="k">产物</span>
                    <span className="v">{tpl.doc} · 归档至「文件」屏</span>
                  </div>
                  <div className="sumrow">
                    <span className="k">文风</span>
                    <span className="v">{cfg.tone}</span>
                  </div>
                </div>

                <div className="railnext">
                  <div className="lab">下次运行</div>
                  <div className="val">{nextRunText(cfg.period, cfg.time)}</div>
                  <div className="note">预计 1 份 {tpl.doc} · 约 12 页</div>
                </div>

                {boundRequired < totalRequired ? (
                  <div className="railwarn">
                    <Icon name="warn" size={13} style={{ flex: "none", marginTop: 1 }} />
                    <span>核心指标槽未绑定，保存后报告将标记缺数据。</span>
                  </div>
                ) : (
                  <div className="railwarn ok">
                    <Icon name="check" size={13} style={{ flex: "none", marginTop: 1 }} />
                    <span>必需槽位已齐，可以保存为定期计划。</span>
                  </div>
                )}
              </div>
            </aside>
        </div>
      </div>

      <div className="actionbar">
        <div className="ab-left">
          {boundRequired < totalRequired ? (
            <span className="warntext">
              <Icon name="warn" size={13} />
              <span>
                核心指标槽未绑定（{boundRequired}/{totalRequired}）· 保存后报告将标记缺数据
              </span>
            </span>
          ) : (
            <span className="warntext ok">
              <Icon name="check" size={13} />
              <span>必需槽位已绑定，保存后按周期自动运行</span>
            </span>
          )}
        </div>
        <div className="ab-right">
          <button className="btn" type="button" onClick={() => setToast("试跑报告已生成，正在做数字核对…")}>
            <Icon name="play" size={13} />
            生成试跑报告
          </button>
          <button className="btn" type="button" onClick={() => setToast("推送预览已打开，本次不发信")}>
            <Icon name="mail" size={13} />
            预览推送消息
          </button>
          <button
            className="btn primary"
            type="button"
            onClick={() => setToast(`已保存，计划将于 ${nextRunText(cfg.period, cfg.time)} 首次运行`)}
          >
            保存并启用计划
          </button>
        </div>
      </div>

      {toast ? (
        <div className="toast" role="status">
          <Icon name="check" size={13} stroke={2} />
          {toast}
        </div>
      ) : null}
    </section>
  );
}

Object.assign(window, { ConfigPanel, nextRunText });
