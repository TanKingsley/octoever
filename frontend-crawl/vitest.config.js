/* Vitest 配置 —— 只测 pinia stores 纯函数/状态转换，不 mount 组件（项目纯 JS 无 tsconfig）。
   环境 node：parseMetrics 等为纯函数，无需 jsdom；store 导入在 node 下安全（浏览器 API 仅在动作内）。 */
import { defineConfig } from 'vitest/config'

export default defineConfig({
  test: {
    environment: 'node',
    include: ['src/**/*.test.js'],
  },
})
