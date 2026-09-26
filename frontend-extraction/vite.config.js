import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  base: '/extraction-dist/',
  build: {
    outDir: '../src/octoever/static/extraction-dist',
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
    // ⚠️ 这里**故意没有** `vue: 'vue/dist/vue.esm-bundler.js'` 那条 alias（原先挂着，
    //    理由写的是「八爪鱼动画组件需要模板编译器」—— **那句话是错的**）：
    //    四个八爪鱼组件（TaskOctopus / TaskChainOctopus / ReviewOctopus / CostOctopus）
    //    都是普通 SFC，模板在**构建期**就由 @vitejs/plugin-vue 编完了。
    //    全仓零字符串 `template` 选项、零 `new Function`/`eval`、`index.html` 的 `#app` 是空的
    //    ⇒ 没有任何东西走运行时编译，那条 alias 只是白搭进完整构建的 107KB（gzip 39KB）。
    // 🔴 它**换不来** CSP 收窄：`unsafe-eval` 是**门户**要的
    //    （`src/octoever/static/js/app.js` 几十处字符串 `template:` + 随附的
    //    `vue.global.prod.js` 是含编译器的完整构建），与本工程无关。
    //    谁想摘 `unsafe-eval`，前提是先把门户预编译掉 —— 见 `middleware/security.py` 那段。
    alias: { '@': '/src' },
  },
})
