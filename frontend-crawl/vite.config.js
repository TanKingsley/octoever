import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  // 与 /extraction-dist 同款：构建产物由 FastAPI 挂载在 /crawl-dist 下
  base: '/crawl-dist/',
  build: {
    outDir: '../src/octoever/static/crawl-dist',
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
