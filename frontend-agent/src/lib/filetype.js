/* ===== 「这是一份什么文件」—— 后缀 → 字形，**只留这一份** =====
   🔴 为什么提出来：对话屏的附件 chip（`ChatView.vue`）与「文件」屏左边那一列
   （`FilesView.vue`）显示的是**同一个东西** —— 用户扫一眼就要认出"这是个 PDF /
   表格 / 图片"。各写一份的话，将来一处加了 `pptx`、另一处没跟着加，同一种文件
   在两个屏上长得不一样，而**两边都看着对**（同 `lib/format.js::sizeText` 那条理由）。
   ⇒ 本函数是从 `ChatView.vue` 原来那份搬过来的，映射一个键都没动。

   🔴 键是**后缀**、取值是**封闭集合** ⇒ "认不出的后缀"这一支在界面上**不可能**出现
   （上传端点先按白名单拒掉），真出现了回落到 `file` —— ⛔ 不是空白。
   ⚠️ `ext` 由服务端给的是**白名单校验的产物**（⛔ 不是从 `filename` 现切的开放集合），
   所以这里可以放心按它分叉。
   ⚠️ `csv` 与 `xlsx` / `xls` **共用** `excel`：主仓另有一颗逐字可拷的 `csv`，但它里面
   是一个 `<text>CSV</text>` —— 12px 下那是一团糊，而这一族的页面轮廓本来就一样、
   分辨全靠那个小色块的**颜色**。两者都是"表格"，合并是**有意的**。
*/
import { Icons } from '../components/icons.js'

export const ATT_ICONS = {
  pdf: Icons.pdf,
  docx: Icons.word, doc: Icons.word,
  xlsx: Icons.excel, xls: Icons.excel, csv: Icons.excel,
  pptx: Icons.ppt,
  html: Icons.html,
  md: Icons.text, txt: Icons.text,
  png: Icons.image, jpg: Icons.image, jpeg: Icons.image,
  webp: Icons.image, gif: Icons.image,
  // ⚠️ 真正认不出的后缀落在下面那句默认里，就是 `file` 的意思。
  // 🆕 2026-11-07：`pptx` / `html` / `md` / `txt` 不再落兜底 —— 用户问「为什么这几个
  // 格式的标签没有颜色」：兜底 = `file` = 中性灰。各自有字形 ⇒ `attKind` 现推出色族。
}

export function attIcon(ext) {
  return ATT_ICONS[String(ext || '').toLowerCase()] || Icons.file
}

/* ===== 「它属于哪一族」—— 给药丸上色（CSS：`.fl-ext.pdf` / `.doc` / `.sheet` / `.image`）=====

   🔴🔴 **从 `attIcon` 现推，⛔ 不另抄一张「后缀 → 色族」表**：两张表迟早只改一张
   （新加一个后缀、只加进其中一张），而症状是**那一份文件的药丸颜色不对** ——
   屏上看着一切正常，谁也不会去比对两张表。按"它用的是哪一枚字形"归类则
   **结构上不可能**与图标分叉（同 `lib/format.js::sizeText` 那条「只留一份」的理由）。
   ⚠️ 认不出的后缀回落到**空串** ⇒ 药丸走 `.fl-ext` 那条**中性**底色，
   ⛔ 不是随手挑一族的颜色给它 —— 「不知道是什么」不该长成「这是个 PDF」。
   🆕 2026-11-07：`md` / `txt` / `pptx` / `html` 已有自己的字形与色族，不再落这条兜底
   （用户报「这几个格式的标签没有颜色」）。
   ⚠️ 比的是 `Icons.*` 的**字符串本身**（`attIcon` 返回的就是那几串常量）⇒ 七族必须两两不同；
   真撞了也不会崩，只是那一族的颜色画错（下面 Ⓕ24 / Ⓥ18 把七族钉住）。 */
export function attKind(ext) {
  const ic = attIcon(ext)
  if (ic === Icons.pdf) return 'pdf'
  if (ic === Icons.word) return 'doc'
  if (ic === Icons.excel) return 'sheet'
  if (ic === Icons.ppt) return 'ppt'
  if (ic === Icons.html) return 'web'
  if (ic === Icons.text) return 'text'
  if (ic === Icons.image) return 'image'
  return ''
}
