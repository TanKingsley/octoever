---
name: no-auto-commit
description: 不要自动提交代码，等用户明确说"提交"或"commit"时再提交
metadata:
  type: feedback
---

不要自动执行 `git commit`。只有当用户明确说出"提交"、"commit"、"代码提交下"等指令时才执行。

**Why:** 用户觉得提交频次太高，希望自己控制提交节奏。

**How to apply:** 代码改动完成后不自动 commit，等待用户指令。可以在改动完成时提醒"改动已完成，需要提交吗？"但不主动提交。打 tag 和创建 docs/versions 也一并等到用户要求提交时再做。

关联：[[tag-version-docs]] — 提交时记得同步 docs/versions
