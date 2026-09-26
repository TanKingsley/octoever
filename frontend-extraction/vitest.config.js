/* Vitest 配置 —— 与 `frontend-crawl/vitest.config.js` 同款：只测 pinia store 的状态转换，
   不 mount 组件（本工程纯 JS、无 tsconfig）。
   环境 node：不加载样式表也不跑图表，store 导入在 node 下安全
   （`window` 只在动作里碰，`stores/app.js` 的深链读取自带 try/catch、`icons` 自带 typeof 守卫）。 */
import { defineConfig } from 'vitest/config'

export default defineConfig({
  test: {
    environment: 'node',
    include: ['src/**/*.test.js'],
  },
})
