# DAG 画布连线预览 — 坐标转换陷阱

## 问题

端口拖拽连线时，蓝色虚线预览初始就非常长，且不跟随光标，弧度和鼠标位置完全对不上。

## 根因

`e.clientX/Y` 是相对**浏览器窗口左上角**的坐标，但 SVG 的坐标系原点在**画布元素左上角**。中间差了一个 `canvas.getBoundingClientRect()` 的偏移量。

```javascript
// ❌ 错误 — 缺少画布偏移补偿
dagTempX.value = (e.clientX / zoom) - panX;

// ✅ 正确 — 先减画布偏移，再转换到 DAG 空间
var rect = canvasEl.getBoundingClientRect();
dagTempX.value = (e.clientX - rect.left) / zoom - panX;
```

## 解决

1. `_dagCanvasEl` — 首次 `dagMouseMove` 缓存画布 DOM 引用
2. `_dagSyncTemp(e)` — 统一转换函数：`(clientX - canvasRect.left) / zoom - panX`
3. `dagPortOutDown` — 初始坐标设为端口本身位置，线段从零长开始

## 影响范围

三处画布（数据流编排 / 调度策略编辑器 / 任务链创建抽屉）都受益，因为共用同一套 DAG 编辑函数。

## 扩展

任何涉及「鼠标事件坐标 → SVG/Canvas 内部坐标」的场景，都必须补偿 DOM 元素在页面中的偏移量。拖拽放置（`dagCanvasDrop`）已经正确处理，但连线预览此前漏了。
