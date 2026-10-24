# 爬虫采集源整页详情空白修复（v0.38.1）

右详情面板「查看全部」跳转的采集源整页详情（`#/sources/{id}`）打开即空白——不是入口多余，而是
SourceDetailView 一个**跨行时序（TDZ）**bug 让组件 setup 期直接崩掉。修好后保留入口。

> 单 commit `fix(crawl)` 一次落地（源码 + 前端产物同树）。前置主线仍见 `13-爬虫站点授权域扩展与采集前台体验收官-v0.38.0.md`。

## v0.38.1 — 整页详情空白修复（2026-09-04）

### 根因：watch 引用后置声明的 const（TDZ）

`watch` 引用了声明在它**之后**的 `const incrOn`。Vue 3.5 非 immediate `watch(getter, cb)`
也会在**创建时同步跑一次 getter 播种 oldValue**（reactivity `doWatch`：cb 非 immediate →
`oldValue = effect.run()`），于是 setup 期间就在 `incrOn` 初始化前读了它 → `ReferenceError` →
组件 setup 崩 → 整页空白。

第一次尝试把 watch 源改 getter 惰性读**只推迟了读的时机**（仍在 setup 期 effect.run() 里），
报错依旧（页面能渲染但 console 残留 `Cannot access 'Y' before initialization`）。正确修法是把
**watch 挪到 `incrOn` 声明之后**（[SourceDetailView.vue:344-349](../../frontend-crawl/src/views/SourceDetailView.vue)）。

- 顺手补 `immediate: true`：否则从采集源列表点进来时源已加载、`incrOn` 初始即 true，
  watcher 只播种不触发，「已见 N 条」增量基线永不拉取。
- 全仓扫查其它 `watch(` 调用：均引用前置声明或提升的函数，无第二处同类隐患。

### 验证

- headless 浏览器实测（真实后端 + 伪造 admin JWT 点「查看全部」）：整页详情完整渲染
  （配置回显 + 版本快照区 + 本源任务历史区），console / pageerror **零报错**。
- `npm run build` 一次过（60 模块），产物 `js/index.B7ZYRUoz.js`（`index.html` 引用同步更新，
  旧 `index.CT9SUP_6.js` 移除）。

### 部署要点

- **纯前端修复**：零后端改动 / 零迁移 / 零 env。升级 `git pull && docker compose restart octoever`
  或直接重启（前端产物已随 commit 提交 crawl-dist）。

> 落地：`fix(crawl)` commit → 本 docs(version) commit → tag `v0.38.1`。
