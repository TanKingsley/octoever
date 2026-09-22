import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// 与 frontend-extraction / frontend-crawl 同一套约定：
//   base = '/<mod>-dist/'（构建产物里的资源引用要带这个前缀）
//   outDir 直接落进 src/octoever/static/<mod>-dist（**产物入库**，CI 校验一致性）
//
// ⚠️ 没有 `vue: 'vue/dist/vue.esm-bundler.js'` 那条 alias —— 那是 extraction 给
// 运行时模板编译的八爪鱼组件用的。本工程全部是 SFC，走默认的 runtime-only 构建
// （体积更小，也不需要 CSP 的 'unsafe-eval'）。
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
