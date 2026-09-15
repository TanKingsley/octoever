import { describe, it, expect } from 'vitest'
import { trackCount, pageSizeFor, gridPlan, metricsWorthHiding, fillHeightFor, slicePage,
         GRID_GAP, PAGER_RESERVE, MAX_ROWS, MAX_STRETCH, MAX_TABLE_ROWS,
         TARGET_PAGE_SIZE } from '../useGridPageSize.js'

/* 层内站点卡自适应分页的**纯计算**部分（v0.75）。

   只测三个纯函数 —— 测量那段（ResizeObserver / getComputedStyle）在 jsdom 里量出来的
   是 0，测它等于测 mock，没意义。真正会出错的恰恰是这里的边界：
   列数解析、可用高为负时不许算出 0 或负数、页码越界必须就地钳回。

   铁律：**pageSize 永远 ≥ 列数**（至少一行），任何输入都不许返回 0 ——
   返回 0 会让 slice 切出空列表，整层站点凭空消失。 */

describe('trackCount —— 从 gridTemplateColumns 数列数', () => {
  it('按空白切轨道', () => {
    expect(trackCount('405.3px 405.3px 405.3px')).toBe(3)
    expect(trackCount('300px')).toBe(1)
  })

  it('多空格/换行也照切（不同浏览器序列化宽度不一）', () => {
    expect(trackCount('  405px   405px  ')).toBe(2)
  })

  it('未布局 / 非网格 → 1 列（不是 0，否则下面会算出空页）', () => {
    expect(trackCount('none')).toBe(1)
    expect(trackCount('')).toBe(1)
    expect(trackCount(null)).toBe(1)
    expect(trackCount(undefined)).toBe(1)
  })
})

describe('pageSizeFor —— 可用高 → 行数 → pageSize', () => {
  const base = { viewH: 900, gridTop: 260, cardH: 300, cols: 3 }

  it('1440×900 三列：扣掉上方常驻与换页栏预留后放 1 行', () => {
    // 900-260-68 = 572 可用；一个行高 316 → 1 行
    expect(pageSizeFor(base)).toBe(3)
  })

  it('高一点的屏多一行（1920×1080 四列 → 2 行）', () => {
    expect(pageSizeFor({ ...base, viewH: 1080, cols: 4 })).toBe(8)   // (1080-260-68+16)/316 = 2 行
  })

  it('行数按「卡高 + 间距」为步长 —— 两行要 656 而不是 640', () => {
    // 可用高 640、卡高 320：只有 640 = 320×2，但两行之间还得塞一个 16px 间距 → 其实只放得下 1 行。
    // 若误按卡高除（floor(640/320) = 2）就会多切一行，最后一行被顶到换页栏底下。
    expect(pageSizeFor({ ...base, gridTop: 177, cardH: 320, cols: 1 })).toBe(1)   // 可用 655
    // 多给一个间距（656）就正好放得下两行
    expect(pageSizeFor({ ...base, gridTop: 176, cardH: 320, cols: 1 })).toBe(2)   // 可用 656
  })

  it('可用高为负（网格顶在视口下方）→ 至少一行，绝不为 0', () => {
    expect(pageSizeFor({ ...base, gridTop: 2000 })).toBe(3)
    expect(pageSizeFor({ ...base, viewH: 0 })).toBe(3)
  })

  it('卡高量不出来（0/NaN）→ 用兜底卡高，不返回 0', () => {
    expect(pageSizeFor({ ...base, cardH: 0 })).toBeGreaterThanOrEqual(3)
    expect(pageSizeFor({ ...base, cardH: NaN })).toBeGreaterThanOrEqual(3)
  })

  it('列数为 0/NaN → 当 1 列（防上游算出 0）', () => {
    expect(pageSizeFor({ ...base, cols: 0 })).toBe(pageSizeFor({ ...base, cols: 1 }))
    expect(pageSizeFor({ ...base, cols: NaN })).toBe(pageSizeFor({ ...base, cols: 1 }))
  })

  it('行数上限封顶（4K 竖屏不一次渲染几十张）', () => {
    expect(pageSizeFor({ ...base, viewH: 20000, cols: 4 })).toBe(4 * MAX_ROWS)
  })

  it('gap / reserve 可覆盖，默认值与实测的换页栏占位一致', () => {
    expect(GRID_GAP).toBe(16)
    expect(PAGER_RESERVE).toBe(68)   // 换页栏 41 + 上边距 12 + 容器下内边距 12 = 65，取 68 留余量
    expect(pageSizeFor({ ...base, reserve: 0 })).toBeGreaterThanOrEqual(pageSizeFor(base))
  })
})

describe('gridPlan —— 行高反推（把一页撑满，不留死缝）', () => {
  const base = { viewH: 900, gridTop: 251, cardH: 181, cols: 3 }

  it('1440×900 收起指标行后三行，行高按可用高均分（向下取整）', () => {
    // 实测：可滚动高 833（不是 900，减去顶栏等外壳）、收起后网格顶边 136、自然卡高 181
    const p = gridPlan({ ...base, viewH: 833, gridTop: 136 })
    expect(p.rows).toBe(3)
    expect(p.pageSize).toBe(9)
    expect(p.rowH).toBe(Math.floor((833 - 136 - 68 - 2 * 16) / 3))   // floor((avail - (rows-1)*gap) / rows)
  })

  it('行高只放大不缩小 —— 可用高还不到一张卡时，维持自然卡高（内容不被压扁）', () => {
    // 只放得下一行、可用高 100 又小于卡高 320 → 不缩，行高保持 320，网格正常滚
    const p = gridPlan({ viewH: 220, gridTop: 120, cardH: 320, cols: 1, reserve: 0 })
    expect(p.rows).toBe(1)
    expect(p.rowH).toBe(320)
  })

  it('行高有拉伸上限 —— 一行的极宽屏不把 248px 的卡拉成 432px', () => {
    const p = gridPlan({ viewH: 500, gridTop: 0, cardH: 248, cols: 1 })
    expect(p.rows).toBe(1)
    expect(p.rowH).toBe(Math.floor(248 * MAX_STRETCH))
  })

  it('量不到高度（可用高 ≤ 0）→ 1 行 + 自然卡高，不返回 0 行', () => {
    const p = gridPlan({ ...base, gridTop: 5000 })
    expect(p).toMatchObject({ rows: 1, pageSize: 3, rowH: 181 })
    expect(gridPlan({ ...base, viewH: 0 }).rowH).toBe(181)
  })
})

/* ── 实测布局对照表（headless Chromium + 生产数据量的，不是估的）──────────────────
   五档的 viewH（可滚动高，已减去外壳）/ 列数 / 网格顶边全部实测：
   指标行挂着时网格顶边 251、收起后 136（指标行连下边距 115）；站点卡**自然高 181px**。
   **改卡片结构或指标行高度后这张表必然要更新** —— 先重新量，再改期望值。
   `rowH` 与 `pageSize` 两列同时被断言：只对张数不对行高的话，「卡片被拉胖」这种问题测不出来。 */
describe('实测布局对照表 —— 每个分辨率恰好放几行、卡片多高、指标行收不收', () => {
  const METRICS_H = 115
  const CARD_H = 181
  const GRID_TOP_SHOWN = 251
  const GRID_TOP_HIDDEN = GRID_TOP_SHOWN - METRICS_H   // 136

  /* [视口, 可滚动高, 列数, 收指标行, 容量张数, 每页张数, 整页行数, 行高]
     卡片侧**不传 target**（2026-09-14 用户拍板「首要的应该是页面铺满」），所以
     **每页张数恒等于容量**、整页行数恒等于容量行数 —— 1680/1920 从原来的 10 张变成 16/20 张。
     ⚠️ 1680/1920 的行高因此从 226（撞 1.25 倍上限）落回 182/190（真按可用高摊）。 */
  const CASES = [
    ['1280×800',  733, 3, false,  6,  6, 2, 199],
    ['1440×900',  833, 3, true,   9,  9, 3, 199],
    ['1512×982',  915, 3, false,  9,  9, 3, 188],
    ['1680×1050', 983, 4, true,  16, 16, 4, 182],
    ['1920×1080', 1013, 5, true,  20, 20, 4, 190],
  ]

  for (const [name, viewH, cols, hide, capacity, pageSize, pageRows, rowH] of CASES) {
    it(`${name} —— ${hide ? '收' : '不收'}指标行，容量 ${capacity} 张、每页 ${pageSize} 张、行高 ${rowH}`, () => {
      const args = { viewH, cardH: CARD_H, cols }
      expect(metricsWorthHiding({ ...args, gridTop: GRID_TOP_HIDDEN, metricsH: METRICS_H })).toBe(hide)
      // 收起才是这一档的真实布局，所以按收起后的网格顶边算最终 plan
      const plan = gridPlan({ ...args, gridTop: hide ? GRID_TOP_HIDDEN : GRID_TOP_SHOWN })
      expect(plan.capacity).toBe(capacity)
      expect(plan.pageSize).toBe(pageSize)
      expect(plan.pageRows).toBe(pageRows)
      expect(plan.rowH).toBe(rowH)
    })
  }

  /* 用户 2026-09-14 明确要求：*「记住同一屏幕尺寸下行高一致就行」*。
     行高的分母是 `pageRows`（整页画满的行数），与「这一页实际几张」无关 ——
     早先按实际张数摊，同一屏第 1 页 3 行算 199、第 2 页 1 行算 226，两页不一样高。
     这里穷举「同一屏、同一列数」下任意可用高，行高必须是可用高的函数、不掺条目数。 */
  it('行高只由屏幕尺寸决定：同一 (可用高, 列数) 下算多少遍都是同一个值', () => {
    /* 两个口径都扫：卡片（不传 target，铺满）与表格（target 10）。 */
    for (const target of [0, TARGET_PAGE_SIZE]) {
      for (let viewH = 600; viewH <= 1200; viewH += 7) {
        for (const cols of [2, 3, 4, 5]) {
          const args = { viewH, gridTop: 136, cardH: CARD_H, cols, target }
          const a = gridPlan(args)
          const b = gridPlan(args)
          expect(a.rowH).toBe(b.rowH)
          /* pageRows × rowH + (pageRows-1) × gap 不超过可用高 —— 整页铺满也不会顶出滚动条
             （rowH 撞上 1.25 倍上限时是**填不满**，不是溢出）。 */
          const avail = viewH - 136 - PAGER_RESERVE
          expect(a.pageRows * a.rowH + (a.pageRows - 1) * GRID_GAP).toBeLessThanOrEqual(avail + 1)
        }
      }
    }
  })

  /* 卡片侧「按容量铺满」的核心不变式：一整页恰好排满 rows 行，不多不少、
     也不会因为 target 的介入而空出格子。 */
  it('卡片侧（不传 target）：pageSize === capacity、pageRows === rows，整页零空位', () => {
    for (let viewH = 500; viewH <= 1400; viewH += 13) {
      for (const cols of [2, 3, 4, 5, 6]) {
        const p = gridPlan({ viewH, gridTop: 136, cardH: CARD_H, cols })
        expect(p.pageSize).toBe(p.capacity)
        expect(p.pageRows).toBe(p.rows)
        expect(p.pageSize % p.cols).toBe(0)
      }
    }
  })
})

/* ── 表格视图的实测对照表 ────────────────────────────────────────────────────
   表格复用 gridPlan，只是 `cols=1`、**行间没有 gap**、**不反推行高**（maxStretch=1）。
   行高全部实测，且**同一张表在不同分辨率下行高不同** —— 主题词那列一挤就折行：
   1280×800 是 84px，1440×900 是 63px，1512 及以上是 47px。所以行高必须量，不能写死。

   锚点是**第一个数据行的顶边**（实测 284）而不是表格顶边：表格顶边在表头之上，
   拿它当锚点会把 33px 的表头当成一行内容，正好多算一行出来。 */
describe('表格视图 —— 实测行高/每页行数（列=1、无 gap、不拉伸）', () => {
  const FIRST_ROW_TOP = 284
  /* [视口, 可滚动高, 行高, 一屏几行(容量), 每页几行]
     行矮 → 容量普遍超过 10，**每页恒 10 行**（用户要的「一页十条」）；1280/1440 装不下，
     退让成 4 / 7 行。 */
  const CASES = [
    ['1280×800',  733, 84,  4,  4],
    ['1440×900',  833, 63,  7,  7],
    ['1512×982',  915, 47, 11, 10],
    ['1680×1050', 983, 47, 13, 10],
    ['1920×1080', 1013, 47, 14, 10],
  ]
  /* 表格的上限是 MAX_TABLE_ROWS（40）不是卡片的 MAX_ROWS（8）—— 行矮，8 行封顶不够用，
     漏传这一项会让 1680/1920 上的期望值全被压到 8。 */
  const plan = (viewH, gridTop, rowH) =>
    gridPlan({ viewH, gridTop, cardH: rowH, cols: 1, gap: 0, maxStretch: 1, maxRows: MAX_TABLE_ROWS,
               target: TARGET_PAGE_SIZE })

  for (const [name, viewH, rowH, rows, pageSize] of CASES) {
    it(`${name} —— 行高 ${rowH}，一屏 ${rows} 行、每页 ${pageSize} 行`, () => {
      const p = plan(viewH, FIRST_ROW_TOP, rowH)
      expect(p.rows).toBe(rows)          // 容量（物理上限）
      expect(p.pageSize).toBe(pageSize)  // 单列 → 一页的行数就是张数
      expect(p.pageRows).toBe(pageSize)
      // maxStretch=1 时反推值恒等于自然行高：表格行**不会被撑胖**，富余留白在底部
      expect(p.rowH).toBe(rowH)
    })
  }

  /* 表格的真实行高不走 gridPlan 的 rowH（那个按「可用高 = 视口 − 锚点 − PAGER_RESERVE」估，
     与实测行区差十几像素），而是 `fillRowH` 量出来的。它的分母必须是 **pageRows** ——
     用这一页实际行数就会「第 1 页 69px、第 2 页 78px」两页不一样高（用户否掉的口径）。 */
  it('表格行高的分母是整页行数，不是这一页实际几行', () => {
    /* 1512×982：可用行区 631、表头 33。每页 10 行 → 行高 (631-33-2)/10 = 59；
       末页只有 7 行时若按 7 摊会算成 85 —— 两页差 44%，正是要杜绝的。 */
    const fill = (rows) => Math.floor((631 - 33 - 2) / rows)
    const p = plan(915, FIRST_ROW_TOP, 47)
    expect(p.pageRows).toBe(10)
    expect(fill(p.pageRows)).toBe(59)
    expect(fill(7)).not.toBe(fill(p.pageRows))
  })

  it('锚点必须用第一个数据行 —— 用表格顶边会白送一行给 33px 的表头', () => {
    expect(plan(833, 252, 63).rows).toBe(8)          // 表格顶边
    expect(plan(833, FIRST_ROW_TOP, 63).rows).toBe(7) // 第一个数据行（实测值）
  })

  it('行间没有 gap：两行只要 2×行高，不像卡片那样还要多一个 16px 间距', () => {
    // 1680×1050 可用 631：13 行要 611，14 行要 658 —— 差一个 47 就是一行，中间没有缝
    expect(plan(983, FIRST_ROW_TOP, 47).rows).toBe(13)
    expect(plan(983 + 47, FIRST_ROW_TOP, 47).rows).toBe(14)
  })

  it('行数上限（防呆，正常用不到）', () => {
    const p = gridPlan({ viewH: 99999, gridTop: 0, cardH: 47, cols: 1, gap: 0,
                         maxStretch: 1, maxRows: MAX_TABLE_ROWS })
    expect(p.rows).toBe(MAX_TABLE_ROWS)
  })
})

/* `target` = 每页**目标条数**（用户口径：一页十条）。缺省 0 → pageSize 就是容量，
   老调用方与老单测逐字节不变 —— 上面两张对照表不传 target 时测的就是容量口径。 */
describe('gridPlan.target —— 每页目标条数，装不下才退让', () => {
  /* 1680×1050 卡片视图实测：可用高 776、自然卡高 181、gap 16 → 容量 4 行 16 张 */
  const T = { viewH: 776 + 136 + 68, gridTop: 136, cardH: 181, cols: 4 }
  const plan = extra => gridPlan({ ...T, ...extra })

  it('不传 target → pageSize 就是容量（老行为）', () => {
    expect(plan({}).capacity).toBe(16)
    expect(plan({}).pageSize).toBe(16)
    expect(plan({}).pageRows).toBe(4)
    expect(plan({}).rowH).toBe(182)
  })

  it('传 target=10 → 容量 16 也只放 10 张，行高按 3 行摊（不是按容量 4 行）', () => {
    const p = plan({ target: TARGET_PAGE_SIZE })
    expect(p.capacity).toBe(16)
    expect(p.pageSize).toBe(10)
    expect(p.pageRows).toBe(3)
    // floor((776 - 2×16) / 3) = 248 → 撞 1.25 倍上限（226.25）→ 226
    expect(p.rowH).toBe(Math.floor(181 * MAX_STRETCH))
  })

  it('容量不足 target → 退让成容量（1280×800 卡片：容量 6 → 每页 6 张）', () => {
    const p = gridPlan({ viewH: 733, gridTop: 251, cardH: 181, cols: 3, target: TARGET_PAGE_SIZE })
    expect(p.capacity).toBe(6)
    expect(p.pageSize).toBe(6)
    expect(p.pageRows).toBe(2)
  })

  it('表格：容量 11 / 13 / 14 行都只放 10 行', () => {
    for (const [viewH, rows] of [[915, 11], [983, 13], [1013, 14]]) {
      const p = gridPlan({ viewH, gridTop: 284, cardH: 47, cols: 1, gap: 0, maxStretch: 1,
                           maxRows: MAX_TABLE_ROWS, target: TARGET_PAGE_SIZE })
      expect(p.rows).toBe(rows)
      expect(p.pageSize).toBe(10)
      expect(p.pageRows).toBe(10)
    }
  })

  it('容量恰好等于 target → pageRows 与容量行数一致（行高不变）', () => {
    const p = plan({ target: 16 })
    expect(p.pageSize).toBe(16)
    expect(p.pageRows).toBe(4)
    expect(p.rowH).toBe(plan({}).rowH)
  })

  it('pageRows 恒 ≤ rows 且 ≥ 1 —— 行高永远按「放得下」的那几行摊', () => {
    for (let viewH = 400; viewH <= 1400; viewH += 13) {
      for (const cols of [1, 2, 3, 4, 5, 6]) {
        for (const target of [0, 5, 10, 17]) {
          const p = gridPlan({ viewH, gridTop: 136, cardH: 181, cols, target })
          expect(p.pageRows).toBeGreaterThanOrEqual(1)
          expect(p.pageRows).toBeLessThanOrEqual(p.rows)
          expect(p.pageSize).toBeLessThanOrEqual(p.capacity)
        }
      }
    }
  })

  it('非法 target（NaN / 负数 / 字符串）→ 落回容量口径，不产生 0 张的页', () => {
    for (const bad of [NaN, -3, undefined, null, 0, 'x']) {
      expect(plan({ target: bad }).pageSize).toBe(16)
    }
  })
})

/* 判据本身的方向性：同一份布局，「挂着时判该不该收」与「收着时判该不该还」必须同答。
   调用方把 gridTop 归一成收起态就是为了这个（早期版本让两条路径用相反的 delta，结论会打架）。 */
describe('metricsWorthHiding —— 只在「收起真能多放一行」时才收指标行', () => {
  const METRICS_H = 115
  const CARD_H = 181
  /* 调用方契约：传**收起态**的网格顶边。实测的 251 是指标行挂着时的位置 → 减 115 得 136 */
  const at = (viewH, gridTopShown, cols) =>
    metricsWorthHiding({ viewH, gridTop: gridTopShown - METRICS_H, cardH: CARD_H, cols, metricsH: METRICS_H })

  it('1440×900 —— 2 行 → 3 行，收（6 张 → 9 张）', () => {
    expect(at(833, 251, 3)).toBe(true)
  })

  it('1512×982 —— 收了还是 3 行，白丢四张指标卡 → 不收', () => {
    expect(at(915, 251, 3)).toBe(false)
  })

  it('1280×800 —— 收了还是 2 行 → 不收（卡片变矮后这一档从「收」翻成「不收」）', () => {
    expect(at(733, 251, 3)).toBe(false)
  })

  it('1680×1050 —— 3 行 → 4 行，收', () => {
    expect(at(983, 251, 4)).toBe(true)
  })

  it('1920×1080 —— 3 行 → 4 行，收', () => {
    expect(at(1013, 251, 5)).toBe(true)
  })

  it('判据不随当前状态翻转：同一份布局，收着和挂着问出同一个答案', () => {
    const hidden = { viewH: 1013, gridTop: 136, cardH: CARD_H, cols: 5, metricsH: METRICS_H }
    expect(metricsWorthHiding(hidden)).toBe(true)          // 收着，问「该不该保持收着」
    const keep = { viewH: 915, gridTop: 136, cardH: CARD_H, cols: 3, metricsH: METRICS_H }
    expect(metricsWorthHiding(keep)).toBe(false)           // 收着，问「该不该还回来」→ 该还
  })

  it('量不到指标行高（0）→ 恒为「不收」，不会因为噪声把指标行藏掉', () => {
    expect(metricsWorthHiding({ viewH: 833, gridTop: 136, cardH: CARD_H, cols: 3, metricsH: 0 })).toBe(false)
  })
})

/* 换页栏归位：`position:sticky` 只能往回拉、不能往下推，内容比一屏短时它浮在屏幕中间。
   垫高最后一个分组是唯一的解法。数字全是实测的（见下方注释）。 */
describe('fillHeightFor —— 把最后一个分组垫到滚动容器底部', () => {
  /* 实测：`.main-body` 有 12px 下内边距；1680×1050 可滚动高 983、分组顶边 136
     → 垫 983-136-12-2 = 833，分组结尾落在 969，加下内边距 981，差 2px 不到底 → 不出滚动条。
     基线（修之前）1680×1050 第 2 页换页栏离屏幕底 612px。 */
  it('1680×1050：983 高、分组顶边 136、下内边距 12 → 垫 833 高', () => {
    expect(fillHeightFor({ viewH: 983, subTop: 136, padBottom: 12 })).toBe(833)
  })

  it('1440×900 / 1280×800 同式（分组顶边随指标行收不收而不同）', () => {
    expect(fillHeightFor({ viewH: 833, subTop: 136, padBottom: 12 })).toBe(683)
    expect(fillHeightFor({ viewH: 733, subTop: 251, padBottom: 12 })).toBe(468)
  })

  it('永远留 2px 余量 —— 正好等于内容高时浏览器取整会顶出滚动条', () => {
    // 而滚动条一出现 clientHeight 就少 8px → 下一轮 min-height 跟着变小 → 有内容就来回荡
    expect(fillHeightFor({ viewH: 800, subTop: 100, padBottom: 0 })).toBe(698)
    expect(fillHeightFor({ viewH: 800, subTop: 100, padBottom: 0, slack: 0 })).toBe(700)
  })

  it('内容本来就比一屏长（分组顶边在容器底之下）→ 垫 0，不缩内容', () => {
    expect(fillHeightFor({ viewH: 600, subTop: 900, padBottom: 12 })).toBe(0)
    expect(fillHeightFor({ viewH: 600, subTop: 600, padBottom: 0 })).toBe(0)   // 只剩 2px 余量也不垫
  })

  it('量不到（NaN / 未布局）→ 0，宁可不动也不能垫出个负数高', () => {
    expect(fillHeightFor({ viewH: NaN, subTop: 100 })).toBe(0)
    expect(fillHeightFor({ viewH: 800, subTop: NaN })).toBe(0)
    expect(fillHeightFor({ viewH: 800, subTop: 100, padBottom: NaN })).toBe(0)
  })
})

describe('slicePage —— 切片 + 越界页码就地钳回', () => {
  const list = Array.from({ length: 17 }, (_, i) => i + 1)

  it('第一页取前 size 个，并算出总页数', () => {
    expect(slicePage(list, 1, 6)).toEqual({ page: 1, pages: 3, items: [1, 2, 3, 4, 5, 6] })
  })

  it('末页只剩余数', () => {
    expect(slicePage(list, 3, 6).items).toEqual([13, 14, 15, 16, 17])
  })

  it('页码超上界（窗口缩小后残留的旧页码）→ 钳到末页，不返回空页', () => {
    expect(slicePage(list, 9, 6)).toEqual({ page: 3, pages: 3, items: [13, 14, 15, 16, 17] })
  })

  it('页码低于下界（0 / 负数 / null / NaN）→ 钳到第 1 页', () => {
    for (const bad of [0, -3, null, undefined, NaN, 'x']) {
      expect(slicePage(list, bad, 6).page).toBe(1)
      expect(slicePage(list, bad, 6).items).toEqual([1, 2, 3, 4, 5, 6])
    }
  })

  it('空列表 → 1 页 0 项（不是 0 页，换页栏渲染成「第 1 页 / 共 1 页」不自相矛盾）', () => {
    expect(slicePage([], 1, 6)).toEqual({ page: 1, pages: 1, items: [] })
    expect(slicePage(null, 1, 6)).toEqual({ page: 1, pages: 1, items: [] })
  })

  it('size 为 0/非法 → 按 1 兜底（宁可一页一个，也不整页清空）', () => {
    expect(slicePage([1, 2, 3], 1, 0).items).toEqual([1])
    expect(slicePage([1, 2, 3], 2, 0).items).toEqual([2])
  })
})

describe('slicePage —— 切页口径（缺省「前面塞满」；表格可开 even 均分末页）', () => {
  const list = Array.from({ length: 17 }, (_, i) => i + 1)
  const lensOf = (arr, size, opts) => {
    const n = slicePage(arr, 1, size, opts).pages
    return Array.from({ length: n }, (_, i) => slicePage(arr, i + 1, size, opts).items.length)
  }

  it('缺省（卡片侧）→ 每页都吃满容量，末页吃余数：17 个 / 容量 4 = 4/4/4/4/1', () => {
    expect(lensOf(list, 4)).toEqual([4, 4, 4, 4, 1])
    expect(slicePage(list, 1, 10).items).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10])
    expect(slicePage(list, 2, 10).items).toEqual([11, 12, 13, 14, 15, 16, 17])
  })

  /* 卡片侧 2026-09-14 改「按容量铺满」后最要紧的一条：**首页必须吃满**。
     均分会让首页反而空出格子（20 个 / 容量 6 切成 5/5/5/5），与「铺满」正好相反。 */
  it('缺省下首页恒等于容量（除非总数不够一页）', () => {
    for (let total = 0; total <= 40; total++) {
      const arr = Array.from({ length: total }, (_, i) => i)
      for (let cap = 1; cap <= 20; cap++) {
        expect(slicePage(arr, 1, cap).items.length).toBe(Math.min(cap, total))
      }
    }
    const twenty = Array.from({ length: 20 }, (_, i) => i)
    expect(lensOf(twenty, 6)).toEqual([6, 6, 6, 2])
  })

  it('even 打开且容量 ≥ 10 → 与缺省同（前 10 后余）', () => {
    expect(lensOf(list, 10, { even: true })).toEqual([10, 7])
    expect(lensOf(list, 16, { even: true })).toEqual([16, 1])
  })

  it('even 打开且容量 < 10 → 均分（表格 4/4/3/3/3，不是 4/4/4/4/1）', () => {
    expect(lensOf(list, 4, { even: true })).toEqual([4, 4, 3, 3, 3])
    expect(lensOf(list, 7, { even: true })).toEqual([6, 6, 5])
  })

  /* ⚠️ slicePage 拿到的 size 是**已经封过顶的 pageSize**（由 gridPlan 算），不是容量 ——
     「容量 16」永远不会以 16 传进来。这条按真实调用链走一遍（表格：target 10）。 */
  it('容量 16 的屏幕 + target 10（1680×1050 表格）→ pageSize 10 → 切 10 / 7', () => {
    const p = gridPlan({ viewH: 776 + 136 + 68, gridTop: 136, cardH: 181, cols: 4,
                         target: TARGET_PAGE_SIZE })
    expect(p.capacity).toBe(16)
    expect(p.pageSize).toBe(10)
    expect(lensOf(list, p.pageSize, { even: true })).toEqual([10, 7])
  })

  it('容量 11 的屏幕 + target 10（1512×982 表格）→ 同样只放 10 行', () => {
    const p = gridPlan({ viewH: 915, gridTop: 284, cardH: 47, cols: 1, gap: 0, maxStretch: 1,
                         maxRows: MAX_TABLE_ROWS, target: TARGET_PAGE_SIZE })
    expect(p.capacity).toBe(11)
    expect(p.pageSize).toBe(10)
    expect(lensOf(list, p.pageSize, { even: true })).toEqual([10, 7])
  })

  /* 卡片侧的真实调用链：不传 target → pageSize 就是容量（网格每行都排满）。 */
  it('容量 16 的屏幕 + 不传 target（1680×1050 卡片）→ pageSize 16 → 切 16 / 1', () => {
    const p = gridPlan({ viewH: 833 + 120 + 68, gridTop: 120, cardH: 181, cols: 4 })
    expect(p.capacity).toBe(16)
    expect(p.pageSize).toBe(16)
    expect(p.pageRows).toBe(4)
    expect(lensOf(list, p.pageSize)).toEqual([16, 1])
  })

  it('整除时每页一样多', () => {
    expect(lensOf(list, 17)).toEqual([17])
    const twenty = Array.from({ length: 20 }, (_, i) => i)
    expect(lensOf(twenty, 4)).toEqual([4, 4, 4, 4, 4])
    expect(lensOf(twenty, 10)).toEqual([10, 10])
  })

  /* 这条是整个自适应分页的前提：每页条数必须恒 ≤ 容量。撑破一页 = 溢出成滚动条、
     把换页栏顶出屏幕。穷举而非抽样。 */
  it('不变式：任意 总数 × 容量 下，每页 ≤ 容量、合起来不缺不重、页数正确', () => {
    for (let total = 0; total <= 40; total++) {
      const arr = Array.from({ length: total }, (_, i) => i)
      for (let cap = 1; cap <= 20; cap++) {
        const n = Math.max(1, Math.ceil(total / cap))
        expect(slicePage(arr, 1, cap).pages).toBe(n)
        const pages = Array.from({ length: n }, (_, i) => slicePage(arr, i + 1, cap).items)
        for (const p of pages) expect(p.length).toBeLessThanOrEqual(cap)
        expect(pages.flat()).toEqual(arr)
      }
    }
  })

  it('页间差可以 > 1 —— 「每页吃满」的代价就是末页吃余数，不摊平（两个口径都如此）', () => {
    expect(Math.max(...lensOf(list, 10)) - Math.min(...lensOf(list, 10))).toBe(3)
    expect(Math.max(...lensOf(list, 16)) - Math.min(...lensOf(list, 16))).toBe(15)
  })
})
