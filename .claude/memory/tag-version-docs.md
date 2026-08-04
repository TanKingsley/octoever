---
name: tag-version-docs
description: 每次打 git tag 后必须同步创建 docs/versions/ 版本记录
metadata:
  type: feedback
---

每次执行 `git tag vX.Y.Z` 打版本标签后，必须同步在 `docs/versions/` 目录下创建对应的 `vX.Y.Z.md` 版本记录文件。

**Why:** 用户要求每次打 tag 都需要在 docs/versions 里更新版本记录，保持版本可追溯。

**How to apply:**
1. 打完 tag 后，创建 `docs/versions/vX.Y.Z.md`
2. 参考已有文件格式（如 [[v0.15.1]]）：版本号标题、基于哪个版本、问题描述、改造方案、修改文件清单
3. 将该文件也加入 commit（或 amend 到同一 commit 中）
