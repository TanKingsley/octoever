#!/usr/bin/env python3
"""
前端迁移 Diff 审计工具
用法: python3 scripts/diff_frontend.py <原版HTML> <Vite源码目录> [模块名]

模块名可选: tasks|detail|wizard|preview|dag|schedules|configs|models|review|settings|all
默认: all
"""

import re, os, sys
from collections import Counter, defaultdict

# ── 提取器 ──
def extract_vmodel(text): return set(re.findall(r'v-model(?:[:.\w]*)?="([^"]+)"', text))
def extract_vif(text):   return set(re.findall(r'v-if="([^"]+)"', text))
def extract_vfor(text):  return set(re.findall(r'v-for="([^"]+)"', text))
def extract_click(text): return set(re.findall(r'@click(?:\.\w+)*="([^"]+)"', text))
def extract_style(text): return set(re.findall(r'style="([^"]*)"', text))
def extract_class(text): return set(re.findall(r'class="([^"]*)"', text))
def extract_placeholder(text): return set(re.findall(r'placeholder="([^"]*)"', text))
def extract_api_urls(text): return set(re.findall(r"""['"](/api/v1/[^'"\s]+)['"]""", text))
def extract_funcs(text): return set(re.findall(r'(?:function|async function)\s+(\w+)', text))
def extract_computed(text):
    names = re.findall(r'const\s+(\w+)\s*=\s*computed', text)
    return set(names)
def extract_refs(text):
    refs = {}
    for m in re.finditer(r'(?:const|let|var)\s+(\w+)\s*=\s*(ref|reactive)\((.*?)\)', text, re.DOTALL):
        refs[m.group(1)] = m.group(3).strip()[:200]
    return refs
def extract_text_nodes(text):
    """提取 >文字< 中的纯文本节点"""
    return set(re.findall(r'>([^<>{}]{2,80})<', text))

def extract_buttons(text):
    """提取所有按钮，返回 {按钮文本: 出现次数}"""
    btns = Counter()
    for m in re.finditer(r'<button[^>]*>([^<]*)</button>', text):
        label = re.sub(r'<[^>]+>', '', m.group(1)).strip()
        if label:
            btns[label] += 1
    return btns

def extract_icon_usage(text):
    """提取 v-html=\"icons.xxx\" 引用"""
    icons = set(re.findall(r'v-html="icons\.(\w+)"', text))
    icons |= set(re.findall(r"v-html=\"icons\.(\w+)\"", text))
    return icons

# ── 模块定位 ──
MODULE_SECTIONS = {
    'tasks':   (58, 183),      # 任务列表
    'detail':  (184, 344),     # 任务详情
    'wizard':  (1717, 1820),   # 新建任务向导
    'preview': (1952, 2087),   # 结果预览Modal
    'dag':     (345, 438),
    'schedules': (439, 490),
    'dagflow': (491, 611),
    'configs': (612, 709),
    'models':  (710, 772),
    'review':  (773, 918),
    'settings_alerts':  (919, 1082),
    'settings_cost':    (1083, 1321),
    'settings_review':  (1322, 1417),
    'settings_schedule':(1418, 1716),
    'settings_perm':    (1680, 1716),
}

VITE_FILES = {
    'tasks':    'frontend-extraction/src/views/TasksView.vue',
    'detail':   'frontend-extraction/src/views/TasksView.vue',
    'wizard':   'frontend-extraction/src/views/TasksView.vue',
    'preview':  'frontend-extraction/src/views/TasksView.vue',
    'dag':      'frontend-extraction/src/views/DagView.vue',
    'schedules':'frontend-extraction/src/views/SchedulesView.vue',
    'dagflow':  'frontend-extraction/src/views/DagFlowView.vue',
    'configs':  'frontend-extraction/src/views/ConfigsView.vue',
    'models':   'frontend-extraction/src/views/ModelsView.vue',
    'review':   'frontend-extraction/src/views/ReviewDeskView.vue',
    'settings': 'frontend-extraction/src/views/SettingsView.vue',
}

STORE_FILES = [
    'frontend-extraction/src/stores/tasks.js',
    'frontend-extraction/src/stores/app.js',
    'frontend-extraction/src/stores/configs.js',
    'frontend-extraction/src/stores/models.js',
    'frontend-extraction/src/stores/schedules.js',
]

# ── 主流程 ──
def diff_module(orig_text, vite_text, module_name):
    report = []
    h = lambda s: report.append(f"\n{'─'*50}\n  {s}\n{'─'*50}")

    h(f"模块: {module_name}")

    # 1. 按钮数量对比
    orig_btns = extract_buttons(orig_text)
    vite_btns = extract_buttons(vite_text)
    all_labels = set(list(orig_btns.keys()) + list(vite_btns.keys()))
    diffs = []
    for label in sorted(all_labels):
        o, v = orig_btns.get(label, 0), vite_btns.get(label, 0)
        if o != v:
            diffs.append(f"  '{label[:60]}' → 原版:{o}个 Vite:{v}个")
    if diffs:
        h("按钮数量差异")
        report.extend(diffs)

    # 2. v-model 差异
    ovm = extract_vmodel(orig_text)
    vvm = extract_vmodel(vite_text)
    if ovm_only := sorted(ovm - vvm):
        h(f"v-model 原版独有 ({len(ovm_only)}个)")
        for x in ovm_only[:20]: report.append(f"  {x}")
    if vvm_only := sorted(vvm - ovm):
        h(f"v-model Vite独有 ({len(vvm_only)}个)")
        for x in vvm_only[:20]: report.append(f"  {x}")

    # 3. v-if 差异
    ovi = extract_vif(orig_text)
    vvi = extract_vif(vite_text)
    if ovi_only := sorted(ovi - vvi)[:20]:
        h(f"v-if 原版独有 ({len(ovi_only)}个)")
        for x in ovi_only: report.append(f"  {x}")

    # 4. @click 差异
    oc = extract_click(orig_text)
    vc = extract_click(vite_text)
    if oc_only := sorted(oc - vc)[:20]:
        h(f"@click 原版独有 ({len(oc_only)}个)")
        for x in oc_only: report.append(f"  {x}")

    # 5. style 属性差异
    os = extract_style(orig_text)
    vs = extract_style(vite_text)
    if os_only := sorted(os - vs)[:10]:
        h(f"style属性 原版独有 ({len(os_only)}个)")
        for x in os_only: report.append(f"  {x[:100]}")

    # 6. placeholder 差异
    op = extract_placeholder(orig_text)
    vp = extract_placeholder(vite_text)
    if op_only := sorted(op - vp)[:10]:
        h(f"placeholder 原版独有")
        for x in op_only: report.append(f"  '{x}'")

    # 7. API URL 差异
    ou = extract_api_urls(orig_text)
    vu = extract_api_urls(vite_text)
    if ou_only := sorted(ou - vu):
        h(f"API URL 原版独有 ({len(ou_only)}个)")
        for x in ou_only: report.append(f"  {x}")
    if vu_only := sorted(vu - ou):
        h(f"API URL Vite独有 ({len(vu_only)}个)")
        for x in vu_only: report.append(f"  {x}")

    # 8. 函数定义差异
    of = extract_funcs(orig_text)
    vf = extract_funcs(vite_text)
    if of_only := sorted(of - vf)[:15]:
        h(f"函数 原版独有 ({len(of_only)}个)")
        for x in of_only: report.append(f"  {x}()")

    # 9. computed 差异
    ocp = extract_computed(orig_text)
    vcp = extract_computed(vite_text)
    if ocp_only := sorted(ocp - vcp)[:15]:
        h(f"computed 原版独有 ({len(ocp_only)}个)")
        for x in ocp_only: report.append(f"  {x}")

    # 10. 文本节点差异
    ot = extract_text_nodes(orig_text)
    vt = extract_text_nodes(vite_text)
    if ot_only := sorted(ot - vt)[:25]:
        h(f"文本 原版独有 ({len(ot_only)}个)")
        for x in ot_only: report.append(f"  '{x}'")

    # 11. SVG图标使用差异
    oic = extract_icon_usage(orig_text)
    vic = extract_icon_usage(vite_text)
    if oic_only := sorted(oic - vic):
        h(f"SVG图标 原版独有")
        report.append(f"  {', '.join(oic_only)}")
    if vic_only := sorted(vic - oic):
        h(f"SVG图标 Vite独有")
        report.append(f"  {', '.join(vic_only)}")

    # 12. ref/reactive 初始值差异
    ore = extract_refs(orig_text)
    vre = extract_refs(vite_text)
    diffs = []
    for k in sorted(set(list(ore.keys()) + list(vre.keys()))):
        ov = ore.get(k, '---')
        vv = vre.get(k, '---')
        if ov != vv and ('task' in k.lower() or 'filter' in k.lower() or 'new' in k.lower() or 'page' in k.lower() or 'select' in k.lower() or 'wizard' in k.lower() or 'detail' in k.lower() or 'preview' in k.lower()):
            diffs.append(f"  {k}: 原版={ov[:80]} | Vite={vv[:80]}")
    if diffs:
        h("ref/reactive初始值差异")
        report.extend(diffs)

    return '\n'.join(report)


def main():
    if len(sys.argv) < 3:
        print("用法: python3 scripts/diff_frontend.py <原版HTML> <Vite源码目录> [模块名]")
        sys.exit(1)

    orig_path = sys.argv[1]
    vite_dir = sys.argv[2]
    module_filter = sys.argv[3] if len(sys.argv) > 3 else 'all'

    orig_text = open(orig_path).read()
    orig_script = orig_text[orig_text.index('<script>'):orig_text.rindex('</script>')]
    orig_template = orig_text[:orig_text.index('<script>')]

    vite_all = {}
    for name, path in VITE_FILES.items():
        full = os.path.join(vite_dir, '..', path)
        if os.path.exists(full):
            vite_all[name] = open(full).read()
    for sf in STORE_FILES:
        full = os.path.join(vite_dir, '..', sf)
        if os.path.exists(full):
            vite_all[sf.split('/')[-1].replace('.js','')] = open(full).read()

    modules_to_check = list(MODULE_SECTIONS.keys()) if module_filter == 'all' else [module_filter]
    if module_filter == 'all':
        modules_to_check = [m for m in MODULE_SECTIONS if m in VITE_FILES]

    full_report = []
    full_report.append(f"# 前端迁移 Diff 审计报告")
    full_report.append(f"# 原版: {orig_path}")
    full_report.append(f"# Vite: {vite_dir}")
    full_report.append(f"# 时间: {__import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M')}")
    full_report.append(f"# 模块: {module_filter}\n")

    for mod in modules_to_check:
        start, end = MODULE_SECTIONS[mod]
        orig_mod_text = orig_template
        # 提取模块区间的完整HTML
        lines = orig_template.split('\n')
        # 简单方式：用行号范围
        orig_section = '\n'.join(lines[start-1:end])

        vite_key = mod if mod in VITE_FILES else 'settings'
        vite_mod_text = vite_all.get(vite_key, '')

        # 也加入 script 中的相关函数
        orig_full = orig_section + '\n' + orig_script
        vite_full = vite_mod_text

        report = diff_module(orig_full, vite_full, mod)
        if report.strip():
            full_report.append(report)

    # 写入文件
    out_path = os.path.join(vite_dir, '..', 'DIFF_REPORT.md')
    with open(out_path, 'w') as f:
        f.write('\n'.join(full_report))
    print(f"报告已生成: {out_path}")
    print(f"共检查 {len(modules_to_check)} 个模块")

if __name__ == '__main__':
    main()
