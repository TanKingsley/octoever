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
  png: Icons.image, jpg: Icons.image, jpeg: Icons.image,
  webp: Icons.image, gif: Icons.image,
  // ⚠️ `md` / `txt` **故意不列** —— 它们落在下面那句默认里，就是 `file` 的意思。
}

export function attIcon(ext) {
  return ATT_ICONS[String(ext || '').toLowerCase()] || Icons.file
}
