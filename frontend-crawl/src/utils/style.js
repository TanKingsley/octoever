// 采集源状态 pill 的样式单一来源 —— 各视图此前各写一份内联色表（颜色还绕过 token），
// 这里收敛为一份：背景 = 语义 -light，文字色 = 语义色（pending_approval 用 warning-strong 深色）。
export const STATUS_PILL = {
  draft: { background: 'var(--c-surface-alt)', color: 'var(--c-text-muted)' },
  auto_check: { background: 'var(--c-info-light)', color: 'var(--c-info)' },
  pending_approval: { background: 'var(--c-warning-light)', color: 'var(--c-warning-strong)' },
  approved: { background: 'var(--c-success-light)', color: 'var(--c-success)' },
  rejected: { background: 'var(--c-danger-light)', color: 'var(--c-danger)' },
}

export function statusPill(status) {
  return STATUS_PILL[status] || STATUS_PILL.draft
}
