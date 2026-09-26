import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// 与 frontend-extraction / frontend-crawl 同一套约定：
//   base = '/<mod>-dist/'（构建产物里的资源引用要带这个前缀）
//   outDir 直接落进 src/octoever/static/<mod>-dist（**产物入库**，CI 校验一致性）
//
// ⚠️ 没有 `vue: 'vue/dist/vue.esm-bundler.js'` 那条 alias —— 本工程全部是 SFC，
// 走默认的 runtime-only 构建，体积更小。
//    🔴 [更正 2026-09-26] 此处原文写的是「那条 alias 是 extraction 给运行时模板编译的
//    八爪鱼组件用的」—— **这句话不成立**：extraction 的四个八爪鱼组件同样是普通 SFC，
//    模板构建期就编完了；extraction 全仓零字符串 `template` 选项，它那条 alias 同样没有
//    依据（已随本批删掉，见它的 vite.config.js）。
//    🔴 但**别**由此推断「可以摘掉 CSP 的 'unsafe-eval'」—— 需要它的是**门户**
//    （`src/octoever/static/js/app.js` 几十处字符串模板 + 随附的 `vue.global.prod.js`
//    是含编译器的完整构建），与这三个 vite 前端无关。判断依据是「谁真有字符串模板」，
//    ⛔ 不是「哪个前端用了 vue」。
export default defineConfig({
  plugins: [vue()],
  base: '/agent-dist/',
  build: {
    outDir: '../src/octoever/static/agent-dist',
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
