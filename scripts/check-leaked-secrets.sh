#!/usr/bin/env bash
# 🔴 凭据泄漏闸 —— 禁止把真实凭据提交进仓库。CI **硬闸**（绝不 `|| true`）。
#
# ## 为什么有这个闸（2026-09-23）
#
# `src/data/` 是 v0.14.2 之前 store 的数据目录，之后迁到了**项目根** `data/`。
# 但 `.gitignore` 里写的 `data/default/` 只管项目根那条 —— `src/data/default/` 是**另一个路径**，
# 于是那 8 个陈旧快照一直留在索引里，**连同 `alert_channels.json` 里的真实凭据一起被推上了远端**：
# yeah.net SMTP 授权码 · 企业微信机器人 webhook · 飞书 webhook + `sign_key`。
#
# v0.93.1 只做了「停止跟踪」（`git rm --cached` + `.gitignore` 加 `src/data/`）——
# 🔴 **那不是修好**：blob 仍在历史里，远端那份也在。已经公开出去的串收不回来，
# **那份债只能靠轮换凭据来清**（让旧值失效）。本闸防的是**下一个**。
#
# ⚠️ 本闸扫的是 `git ls-files`（**已跟踪文件**），**不扫历史** ——
# 历史里的东西扫出来也没法撤回（只能轮换），扫它只会让 CI 永远红。
#
# ## 两类模式，判据不同
#
# **A. 确定性形状** —— 命中的那段**就是**凭据本身（webhook URL / API key / 私钥块）。
#    扫全部已跟踪文本文件。零误报可期（实测本仓 880 个跟踪文件零命中）。
#
# **B. 赋值形状** —— `"password": "<字面量>"` 之类。**只扫数据/配置文件**，并过滤占位符
#    （`<...>` / `${...}` / xxx / your / example / changeme / placeholder / *** / redacted）。
#    两条**刻意**的边界：
#      · **不扫代码**（`.py`/`.js`/`.vue`）：那里的 `"password": settings.smtp_password`
#        是**引用不是值**，扫了满屏误报（实测 20+ 条全是这种）。
#      · **不扫构建产物**（`*-dist/`、`dist/`、`*.min.js`）：minified 代码里全是随机串，
#        是误报主源。真凭据若被打进产物，源头一定在源码或运行期注入 —— 拦源码那道就够。
#
# ## 用法
#
#     bash scripts/check-leaked-secrets.sh      # 0 = 干净；1 = 命中
#
# 🔴 命中时**只打印掩码后的片段**（`前 8 位…长度`）—— CI 日志本身也是泄漏面，
# 把命中的凭据原文打进日志等于换个地方再泄一次。
set -uo pipefail

cd "$(git rev-parse --show-toplevel)" 2>/dev/null || {
  echo "❌ 不在 git 仓库里"; exit 2
}

FAIL=0

# ── 掩码：够定位、不够复用 ────────────────────────────────────────────────
_mask() {
  local s="$1"
  if [ "${#s}" -le 12 ]; then printf '%s' "${s:0:4}…（长度 ${#s}）"
  else printf '%s' "${s:0:8}…（长度 ${#s}）"; fi
}

# ── 扫一遍并报告 ──────────────────────────────────────────────────────────
# $1=标题  $2=正则  $3=文件清单（换行分隔）  $4=附加排除正则（可选，作用于命中片段）
#
# ⚠️ 用 `grep -H` **强制带文件名**：只传一个文件时 GNU grep 默认不打印文件名，
# 而解析要靠 `file:line:match` 三段式（踩过：临时仓里只 tracked 一个文件 ⇒ 解析全空）。
# ⚠️ 用 herestring 而不是管道喂 while：管道会把循环丢进子shell，`FAIL=1` 就丢了。
_scan() {
  local title="$1" re="$2" files="$3" extra="${4:-}"
  local hits line file rest lineno matched
  hits="$(printf '%s\n' "$files" | tr '\n' '\0' \
          | xargs -0 grep -nHEo -- "$re" 2>/dev/null \
          | grep -vE '/(dist|-dist)/|\.min\.js$' || true)"
  if [ -n "$extra" ]; then
    hits="$(printf '%s\n' "$hits" | grep -viE "$extra" || true)"
  fi
  [ -z "$hits" ] && return 0

  FAIL=1
  echo "❌ $title"
  while IFS= read -r line; do
    [ -z "$line" ] && continue
    file="${line%%:*}"; rest="${line#*:}"; lineno="${rest%%:*}"; matched="${rest#*:}"
    printf '   %s:%s  →  %s\n' "$file" "$lineno" "$(_mask "$matched")"
  done <<< "$hits"
  return 0
}

# ── A. 确定性形状（全部已跟踪文件）─────────────────────────────────────────
ALL_FILES="$(git ls-files)"
echo "扫描 $(printf '%s\n' "$ALL_FILES" | wc -l | tr -d ' ') 个已跟踪文件…"

_scan "企业微信机器人 webhook（key 本身即凭据）" \
  'qyapi\.weixin\.qq\.com/cgi-bin/webhook/send\?key=[0-9a-fA-F]{8}-' "$ALL_FILES"
_scan "飞书自定义机器人 webhook（URL 本身即凭据）" \
  'open\.feishu\.cn/open-apis/bot/v2/hook/[0-9a-fA-F]{8}-' "$ALL_FILES"
_scan "钉钉机器人 webhook（access_token 即凭据）" \
  'oapi\.dingtalk\.com/robot/send\?access_token=[0-9a-f]{32}' "$ALL_FILES"
_scan "Slack incoming webhook" \
  'hooks\.slack\.com/services/T[A-Z0-9]{8,}/B[A-Z0-9]{8,}/' "$ALL_FILES"
_scan "Anthropic API key" \
  'sk-ant-api[0-9]{2}-[A-Za-z0-9_-]{40,}' "$ALL_FILES"
_scan "OpenAI API key" \
  'sk-proj-[A-Za-z0-9_-]{40,}' "$ALL_FILES"
_scan "AWS access key id" \
  'AKIA[0-9A-Z]{16}' "$ALL_FILES"
_scan "GitHub token" \
  '(ghp_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{40,})' "$ALL_FILES"
_scan "Slack token" \
  'xox[baprs]-[A-Za-z0-9-]{20,}' "$ALL_FILES"
_scan "私钥块（PEM）" \
  '-----BEGIN [A-Z ]*PRIVATE KEY-----' "$ALL_FILES"

# ── B. 赋值形状（只扫数据/配置文件；排除占位符）───────────────────────────
CFG_FILES="$(git ls-files '*.json' '*.yml' '*.yaml' '*.env*' '*.ini' '*.toml' '*.cfg')"
_scan "数据/配置文件里的明文口令或密钥" \
  '["'"'"']?(password|passwd|pwd|secret|client_secret|sign_key|api_key|apikey|access_token|refresh_token|private_key|webhook_url)["'"'"']?[[:space:]]*[:=][[:space:]]*["'"'"']?[^"'"'"'[:space:]]{10,}' \
  "$CFG_FILES" \
  '<|\$\{|xxx|your|example|changeme|placeholder|\*\*\*|redacted|_key=|secret_ref'

if [ "$FAIL" -ne 0 ]; then
  echo "──────────────────────────────────────────────"
  echo "❌ 检出疑似真实凭据。已跟踪文件里的凭据**必须**先作废（去服务端轮换/重置）、"
  echo "   再改从环境变量或密钥管理读取 —— 只删文件是不够的，blob 已经进了历史。"
  echo "   若确认是**示例/占位值**，请改成明显的占位写法（<KEY> / \${VAR} / xxx）后重跑。"
  exit 1
fi

echo "✅ 凭据检查通过：零命中"
