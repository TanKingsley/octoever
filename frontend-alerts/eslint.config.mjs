/* ESLint 9 flat config —— 纯 JS + Vue SFC（无 tsconfig，不上 vue-tsc）。
   规则取向：硬闸抓「真错误」（未定义变量/语法/危险模式），风格类噪音关掉或降 warn。
   与 frontend-crawl/eslint.config.mjs 同款。 */
import js from '@eslint/js'
import pluginVue from 'eslint-plugin-vue'
import globals from 'globals'

export default [
  { ignores: ['node_modules/**', 'dist/**'] },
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
      'vue/multi-word-component-names': 'off',
      'no-console': 'warn',
      'no-unused-vars': ['warn', { argsIgnorePattern: '^_', varsIgnorePattern: '^_', caughtErrors: 'none' }],
      'no-prototype-builtins': 'off',
    },
  },
]
