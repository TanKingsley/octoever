/* ESLint 9 flat config —— 纯 JS + Vue SFC（无 tsconfig，不上 vue-tsc）。
   规则取向：硬闸抓「真错误」（未定义变量/语法/危险模式），风格类噪音关掉或降 warn。 */
import js from '@eslint/js'
import pluginVue from 'eslint-plugin-vue'
import globals from 'globals'

export default [
  { ignores: ['node_modules/**', 'dist/**', 'src/octoever/static/**'] },
  js.configs.recommended,
  ...pluginVue.configs['flat/essential'],
  {
    files: ['**/*.{js,vue}'],
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: 'module',
      globals: { ...globals.browser, ...globals.node },
    },
    rules: {
      // 单文件组件名未强制多词（现有组件名如 DashboardView 已是 PascalCase，避免噪音）
      'vue/multi-word-component-names': 'off',
      // console 允许但留警告（前端调试日志常有，先 warn 不拦 CI）
      'no-console': 'warn',
      // 未用变量只警告不拦截（模板消费的变量由 vue/script-setup-uses-vars 正确标记；
      // catch (e) 惯用写法，caughtErrors 关闭不报）
      'no-unused-vars': ['warn', { argsIgnorePattern: '^_', varsIgnorePattern: '^_', caughtErrors: 'none' }],
      // 深层链式表达式（现有代码惯用）→ 关噪音
      'no-prototype-builtins': 'off',
    },
  },
]
