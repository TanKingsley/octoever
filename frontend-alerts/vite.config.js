import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  // 与 /extraction-dist、/crawl-dist 同款：产物由 FastAPI 挂载在 /cost-dist 下。
  // v0.97 由 /alerts-dist 正名而来 —— 本 SPA 自 v0.96 起只剩**成本管理**，
  // 告警通知已并回爬虫/提取各自的模块子页，再叫 alerts 名不副实。
  base: '/cost-dist/',
  build: {
    outDir: '../src/octoever/static/cost-dist',
    emptyOutDir: true,
    rollupOptions: {
      output: {
        entryFileNames: 'js/[name].[hash].js',
        chunkFileNames: 'js/[name].[hash].js',
        assetFileNames: 'css/[name].[hash].[ext]',
      },
    },
  },
  resolve: {
    alias: { '@': '/src' },
  },
})
// 注意：刻意**不**加 frontend-extraction 那条 `vue → vue/dist/vue.esm-bundler.js` 别名。
// 那条注释说是「八爪鱼动画组件需要模板编译器」，但本页承载的 4 个文件已逐个 grep 过：
// 没有任何 `template:` 字面量（唯一命中是 notification_template / warn_template 数据字段），
// 全是 <script setup> SFC，模板在构建期由 @vitejs/plugin-vue 编译。
// 加上只会多背 ~14KB gz 的运行时编译器。若将来搬进需要运行时编译的组件，报错是响亮且立刻的
// （"Component provided template option but runtime compilation is not supported"），届时加一行即可。
