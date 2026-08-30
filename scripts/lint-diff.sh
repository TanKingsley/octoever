#!/usr/bin/env bash
# CI lint 真实化：只拦「本次改动新增」的 ruff/mypy 错误（存量债务不阻塞）。
#
# 背景：全仓存量 ruff 1614 / mypy 466 错误是历史债务，直接 `ruff check .` 会让
# CI 永红。本脚本改为对「本次改动的文件」做增量对比 —— 与基线版本相比，错误数
# 只增不降就失败；存量错误原样保留不拦。这样 lint 从「|| true 全吞」变成真实闸。
#
# 用法: bash scripts/lint-diff.sh <base_sha> [<head_sha>]
#   base_sha 必须是本地存在且能 git show 的提交（CI 里用 PR base / push before）
set -uo pipefail

BASE="${1:?usage: lint-diff.sh <base_sha> [<head_sha>]}"
HEAD="${2:-HEAD}"

# 本次改动的 Python 文件（src/ 与 tests/ 下；排除删除）
FILES="$(git diff --name-only --diff-filter=ACMR "$BASE" "$HEAD" -- '*.py' \
  | grep -E '^(src|tests)/' || true)"

if [ -z "$FILES" ]; then
  echo "✅ 无 Python 文件变更，跳过 lint"
  exit 0
fi

FAIL=0

# ── ruff：对每个改动文件，head 错误数不得大于 base ──
for f in $FILES; do
  # base 版本若存在（新增文件则跳过），stdin 喂给 ruff 数错误行
  if git cat-file -e "$BASE:$f" 2>/dev/null; then
    base_ruff="$(git show "$BASE:$f" \
      | ruff check --ignore=E501,F841 --output-format=concise --stdin-filename "$f" - 2>/dev/null \
      | grep -cE ':[0-9]+:[0-9]+:' || true)"
  else
    base_ruff="0"
  fi
  cur_ruff="$(ruff check --ignore=E501,F841 --output-format=concise "$f" 2>/dev/null | grep -cE ':[0-9]+:[0-9]+:' || true)"
  if [ "${cur_ruff:-0}" -gt "${base_ruff:-0}" ]; then
    echo "❌ ruff 错误增加: $f ($base_ruff → $cur_ruff)"
    ruff check --ignore=E501,F841 --output-format=concise "$f" 2>/dev/null | tail -5
    FAIL=1
  fi
done

# ── mypy：整仓跑两遍（base worktree + head 工作区），逐文件对比错误数 ──
if [ -n "$FILES" ]; then
  WORKTREE="/tmp/lint-diff-base"
  git worktree remove --force "$WORKTREE" >/dev/null 2>&1 || true
  if git worktree add --detach -q "$WORKTREE" "$BASE" 2>/dev/null; then
    (cd "$WORKTREE" && mypy --ignore-missing-imports src/octoever/ >/tmp/lint-diff-mypy-base.txt 2>&1) || true
    mypy --ignore-missing-imports src/octoever/ >/tmp/lint-diff-mypy-head.txt 2>&1 || true
    git worktree remove --force "$WORKTREE" >/dev/null 2>&1 || true
    for f in $FILES; do
      # mypy 输出形如 `src/octoever/foo.py:12: error: ...`
      base_mypy="$(grep -cE "^${f}:[0-9]+:.*error:" /tmp/lint-diff-mypy-base.txt || true)"
      cur_mypy="$(grep -cE "^${f}:[0-9]+:.*error:" /tmp/lint-diff-mypy-head.txt || true)"
      if [ "${cur_mypy:-0}" -gt "${base_mypy:-0}" ]; then
        echo "❌ mypy 错误增加: $f ($base_mypy → $cur_mypy)"
        grep -E "^${f}:[0-9]+:.*error:" /tmp/lint-diff-mypy-head.txt | head -5
        FAIL=1
      fi
    done
  else
    echo "⚠️ 无法创建 base worktree，mypy 增量检查跳过（ruff 已拦）"
  fi
fi

if [ "$FAIL" -ne 0 ]; then
  echo "──────────────────────────────────────────────"
  echo "❌ 存在新增 lint/type 错误。存量债务不拦，但你的改动不能引入新错误。"
  echo "   请修复后再提交，或确认这些错误属于存量债务（回退改动后仍存在）。"
  exit 1
fi
echo "✅ lint 增量检查通过（无新增错误）"
