"""上传技能（S5′a）—— **解压安全面**与登记/装卸。

设计稿 ⇒ `docs/archive/agent-skill-unification-design.md` §4 R-2 / §8 拍板 1、3、5、6、7。

本文件守的**不是功能**，是"上传面一经开放就是攻击面"这条：
· 🔴 **每一个被拒的包都必须"盘上什么都没变"**（两遍法的那条契约）；
· 🔴 拒绝的理由必须是**人话**（400 而不是 500）—— 包不对是**调用方**的事；
· 🔴 盘上有目录却没成为一条技能时，**必须看得见**（`problems`）。

🔴 本仓铁律：**没红的用例是空用例**。下面 `MUTATIONS` 就是本文件的变异清单
（跑法：`.venv/bin/python scripts/mutate.py tests/test_agent_skill_upload.py`）。

⚠️ **这里曾经只写了上面那句话、却一条变异都没注册** —— 装置从不跑它，
于是那个"都做过变异验证"的断言**无法被证伪**（2026-10-02 补上的就是这个洞）。
⇒ 下面的清单是**逐条对着 `zipguard` 抬头那张「每一项闸门在挡什么」的表**列的：
**一条闸门一个变异**。

📌 **覆盖边界如实写在这里**（⛔ 别把它读成"本文件每一条断言都配了变异"）：
· ✅ 已覆盖：`zipguard` 的全部闸门（路径 / 符号链接 / 嵌套 zip / 重名 / 后缀白名单 /
  macOS 噪音 / 上传总量 / 单文件 / 解压比 / 解压总量 / 非 zip / 缺 `SKILL.md`）
  + 上传面的安全判据（卸载的路径穿越、撞内置 id、两遍法、超管门、
  400 而不是 500、删除 404、`problems` 必须可见）+ 登记面的形状/成本闸门；
· ⛔ **刻意不覆盖**：`test_nul_in_a_name_is_neutralised_by_the_stdlib` ——
  它钉的是 **CPython `zipfile`** 的行为（`_check_name` 里那道 `\x00` 判据
  **今天根本够不到**，理由见该用例自己的 docstring）。给它配变异只会造出一条
  **假红**（闸门删了它也不红），而那正是本仓最忌的形状。

⚠️ 与 `admin/routes.py::restore_data` 的关系：那边是**同一条路**的第一个实现
（`_MAX_RESTORE_SIZE` / `_MAX_DECOMPRESSION_RATIO` / 祖先冲突预排）。本文件**不**去
测它，但两边的判据要**逐条对得上** —— 少一条就是少一扇门。
"""

from __future__ import annotations

import io
import stat
import zipfile

import pytest
from fastapi.testclient import TestClient

from octoever.agent.skills import frontmatter, uploaded, zipguard

# 变异清单（S5′a 上传面）：tests/test_agent_skill_upload.py
# 🔴 原文必须在目标文件里**恰好出现一次**（`count(old) == 1`）—— 装置会拒掉不唯一的锚。
#    这正是 `false-green-test-traps` 第 21 条：改到别处的同一段文本，红了却被读成本条有效。
# ⚠️ **全部写成五元组 `(名字, 目标文件, 原文, 新文, 钉的用例)`**：本文件一条变异要打三个
#    目标文件（`zipguard` / `uploaded` / `agent_skill_routes`），而**`red` 字段只在五元组
#    里存在** —— 四元组会被读成 `(名字, 目标, 原文, 新文)`，于是"目标文件"变成一行源码，
#    报的是「变异目标文件不存在」（我第一版就是这么写的，装置当场指出来了）。
# `red` 是按**子串**匹配 FAILED 行的 ⇒ 打参数化用例时写函数名就够。


@pytest.fixture(autouse=True)
def _skill_samples(install_skill_samples):
    """本文件**自带样本** —— 出厂「方案 / 流程」注册表自 2026-10-05 起为空。

    见 `docs/archive/agent-skills-removal-plan.md` §0.5（只删内容、留机制）：机制一行未动，
    只是样本不再借生产注册表 —— 测的仍是同一套机制。
    """


MUTATIONS = [
    # ══ zipguard：R-2 的每一条闸门（抬头那张表逐行对应）══
    ('G1 路径闸门丢掉「规范化后必须等于自己 + 含 `..` 就拒」',
     'src/octoever/agent/skills/zipguard.py',
     '    if str(p) != name or p.is_absolute() or ".." in p.parts or not p.parts:',
     '    if str(p) != name or p.is_absolute():',
     'tests/test_agent_skill_upload.py::test_bad_paths_are_rejected'),
    ('G2 符号链接闸门失效（⇒ S6′ 的读附件变成任意文件读）',
     'src/octoever/agent/skills/zipguard.py',
     '    return stat.S_ISLNK((info.external_attr >> 16) & 0xFFFF)',
     '    return False',
     'tests/test_agent_skill_upload.py::test_symlink_is_rejected'),
    ('G3 嵌套 zip 的魔数闸门关掉（改个后缀就绕开全部闸门）',
     'src/octoever/agent/skills/zipguard.py',
     '            if any(data.startswith(m) for m in _ZIP_MAGIC):',
     '            if False:',
     'tests/test_agent_skill_upload.py::test_nested_zip_is_rejected'),
    ('G4 重名条目放行（后写静默覆盖先写）',
     'src/octoever/agent/skills/zipguard.py',
     '            if name in seen:',
     '            if False:',
     'tests/test_agent_skill_upload.py::test_duplicate_entries_are_rejected'),
    ('G5 后缀白名单里混进一个可执行体后缀',
     'src/octoever/agent/skills/zipguard.py',
     '    ".md", ".txt", ".json", ".csv", ".yaml", ".yml",',
     '    ".md", ".txt", ".json", ".csv", ".yaml", ".yml", ".exe",',
     'tests/test_agent_skill_upload.py::test_suffix_whitelist'),
    ('G6 macOS 噪音从「跳过」改成「拒绝」（每个 Mac 用户第一次上传都失败）',
     'src/octoever/agent/skills/zipguard.py',
     '_SKIP_BASENAMES = frozenset({".DS_Store", "Thumbs.db"})',
     '_SKIP_BASENAMES = frozenset({"Thumbs.db"})',
     'tests/test_agent_skill_upload.py::test_macos_junk_is_skipped_not_rejected'),
    ('G7 上传包总量上限关掉（内存先炸）',
     'src/octoever/agent/skills/zipguard.py',
     '    if len(content) > MAX_UPLOAD_BYTES:',
     '    if False:',
     'tests/test_agent_skill_upload.py::test_upload_size_cap'),
    ('G8 单条目上限放宽到形同没有',
     'src/octoever/agent/skills/zipguard.py',
     '            if len(data) > MAX_ENTRY_BYTES:',
     '            if len(data) > MAX_ENTRY_BYTES * 1000:',
     'tests/test_agent_skill_upload.py::test_single_entry_too_large'),
    ('G9 解压比闸门关掉（ZIP 炸弹）',
     'src/octoever/agent/skills/zipguard.py',
     ('            if (len(content) > 1024\n'
     '                    and len(data) > len(content) * MAX_DECOMPRESSION_RATIO):'),
     ('            if (False\n'
     '                    and len(data) > len(content) * MAX_DECOMPRESSION_RATIO):'),
     'tests/test_agent_skill_upload.py::test_decompression_ratio_blocks_a_zip_bomb'),
    ('G10 解压总量闸门关掉',
     'src/octoever/agent/skills/zipguard.py',
     '            if len(data) > remaining:',
     '            if False:',
     'tests/test_agent_skill_upload.py::test_total_uncompressed_budget'),
    ('G11 非 zip 让 `BadZipFile` 冒泡（500 而不是 400 人话）',
     'src/octoever/agent/skills/zipguard.py',
     '        raise SkillPackError("上传的不是一个有效的 ZIP 文件") from e',
     '        raise',
     'tests/test_agent_skill_upload.py::test_not_a_zip_is_a_human_error'),
    ('G12 不查包里有没有 SKILL.md',
     'src/octoever/agent/skills/zipguard.py',
     '    if not any(e.name == SKILL_FILE for e in entries) and strip_single_root(entries)[1] is None:',
     '    if False:',
     'tests/test_agent_skill_upload.py::test_missing_skill_md'),

    # ══ uploaded：登记面的形状/成本闸门（每条各有一个用例）══
    ('U1 卸载的 id 闸门失效（`a/../a` 会删到别处去）',
     'src/octoever/agent/skills/uploaded.py',
     '    if not _ID_RE.match(skill_id):',
     '    if False:',
     'tests/test_agent_skill_upload.py::test_uninstall_refuses_a_path_traversal'),
    ('U2 不与内置注册表查重（合并时后写的表静默赢）',
     'src/octoever/agent/skills/uploaded.py',
     '    if sid in _platform_ids():',
     '    if False:',
     'tests/test_agent_skill_upload.py::test_colliding_with_a_builtin_id_is_refused'),
    ('U3 重传改成「原地覆盖」而不是整体替换（上一版的附件留在盘上）',
     'src/octoever/agent/skills/uploaded.py',
     ('        zipguard.extract(entries, tmp)\n'
     '        if dest.exists():\n'
     '            dest.rename(old)'),
     ('        zipguard.extract(entries, dest)\n'
     '        if False:\n'
     '            dest.rename(old)'),
     'tests/test_agent_skill_upload.py::test_reinstall_with_overwrite'),
    ('U4 两遍法的第二遍先建出目标目录（失败时盘上留下半装态）',
     'src/octoever/agent/skills/uploaded.py',
     ('    root.mkdir(parents=True, exist_ok=True)\n'
     '    tmp = root / f"{_TMP_PREFIX}installing-{sid}"'),
     ('    root.mkdir(parents=True, exist_ok=True)\n'
     '    dest.mkdir(parents=True, exist_ok=True)\n'
     '    tmp = root / f"{_TMP_PREFIX}installing-{sid}"'),
     'tests/test_agent_skill_upload.py::test_install_failure_leaves_nothing_on_disk'),
    ('U5 条数配额关掉',
     'src/octoever/agent/skills/uploaded.py',
     '        if len(existing) >= MAX_SKILLS:',
     '        if False:',
     'tests/test_agent_skill_upload.py::test_max_skills_quota'),
    ('U6 上传的包允许 `staged`（拍板 6 作废）',
     'src/octoever/agent/skills/uploaded.py',
     '    if mode != DRIVE_PROMPT:',
     '    if False:',
     'tests/test_agent_skill_upload.py::test_uploaded_staged_is_refused_in_v1'),
    ('U7 frontmatter 未知键从「报错」改成「静默忽略」',
     'src/octoever/agent/skills/uploaded.py',
     '    unknown = sorted(set(fields) - ALLOWED_KEYS)\n    if unknown:',
     '    unknown = sorted(set(fields) - ALLOWED_KEYS)\n    if False:',
     'tests/test_agent_skill_upload.py::test_unknown_frontmatter_key_is_refused'),
    ('U8 缺键不报（后面拿不到键会炸成另一种错）',
     'src/octoever/agent/skills/uploaded.py',
     '    missing = [k for k in REQUIRED_KEYS if k not in fields]\n    if missing:',
     '    missing = [k for k in REQUIRED_KEYS if k not in fields]\n    if False:',
     'tests/test_agent_skill_upload.py::test_missing_required_key_is_refused'),
    ('U9 名片长度上限（常驻 system 的成本闸门）关掉',
     'src/octoever/agent/skills/uploaded.py',
     '    if len(desc) > MAX_DESCRIPTION_CHARS:',
     '    if False:',
     'tests/test_agent_skill_upload.py::test_description_over_cap_is_refused'),
    ('U10 正文长度上限关掉',
     'src/octoever/agent/skills/uploaded.py',
     '    if len(body) > MAX_BODY_CHARS:',
     '    if False:',
     'tests/test_agent_skill_upload.py::test_body_over_cap_is_refused'),
    ('U11 requires_modules 取值域不校验',
     'src/octoever/agent/skills/uploaded.py',
     '        if unknown_mods:',
     '        if False:',
     'tests/test_agent_skill_upload.py::test_unknown_requires_module_is_refused'),
    ('U12 目录名与 frontmatter 的 id 不一致时不再当场响',
     'src/octoever/agent/skills/uploaded.py',
     '    if fields["id"] != d.name:',
     '    if False:',
     'tests/test_agent_skill_upload.py::test_dir_name_must_match_the_frontmatter_id'),
    ('U13 坏目录静默跳过（`problems` 从此恒空）',
     'src/octoever/agent/skills/uploaded.py',
     '            problems.append({"dir": d.name, "reason": str(e)})',
     '            pass',
     'tests/test_agent_skill_upload.py::test_broken_dir_becomes_a_problem'),

    # ══ 管理端点：权限门与人话错误 ══
    ('U14 读取面不查超管（回的是上传者写进系统提示词的原文）',
     'src/octoever/admin/agent_skill_routes.py',
     # ⚠️ 锚必须覆盖到 `return {` 那两行：`_require_super_admin(request)` 后面
     # 紧跟 `res = uploaded.scan()` 的现在有**两处**（列表 + V3 的导出）
     # —— 只锚前两行会撞成"改的是哪一处？"。
     ('    _require_super_admin(request)\n    res = uploaded.scan()\n'
      '    builds = uploaded.build_ids(res)\n    return {\n'
      '        "skills": [_view(s, builds.get(s.id, uploaded.DIGEST_UNKNOWN))'),
     ('    res = uploaded.scan()\n'
      '    builds = uploaded.build_ids(res)\n    return {\n'
      '        "skills": [_view(s, builds.get(s.id, uploaded.DIGEST_UNKNOWN))'),
     'tests/test_agent_skill_upload.py::test_endpoints_require_super_admin'),
    ('N15 🔴【build 被补成默认版本号】`build` 那格发的是 `s.version or "1.0.0"` —— '
     '用户最先提的那个做法：未版本化这条**合法状态**当场消失（界面那一栏看着"有值了"，'
     '而它既不是作者声明的版本、也不是内容摘要 ⇒ 拿它去对 `skill_versions` 一个字都对不上）',
     'src/octoever/admin/agent_skill_routes.py',
     '"version": s.version, "build": build, "drive_mode": s.drive_mode,',
     '"version": s.version, "build": s.version or "1.0.0", "drive_mode": s.drive_mode,',
     'tests/test_agent_skill_upload.py::test_payload_carries_the_content_digest_as_build'),
    ('U15 包不对回 500（把「你传错了」变成「服务端坏了」）',
     'src/octoever/admin/agent_skill_routes.py',
     '        raise HTTPException(status_code=400, detail=str(e)) from e',
     '        raise HTTPException(status_code=500, detail=str(e)) from e',
     'tests/test_agent_skill_upload.py::test_bad_zip_is_400_not_500'),
    ('U16 `problems` 不下发（盘上有目录却没有任何地方看得见）',
     'src/octoever/admin/agent_skill_routes.py',
     '        "problems": list(res.problems),',
     '        "problems": [],',
     'tests/test_agent_skill_upload.py::test_list_exposes_problems'),
    ('U17 删一条不存在的技能静默 200（界面说删了、盘上没删）',
     'src/octoever/admin/agent_skill_routes.py',
     ('        raise HTTPException(status_code=404,\n'
     '                            detail=f"没有名为 {skill_id!r} 的上传技能")'),
     '        return {"status": "ok", "removed": skill_id}',
     'tests/test_agent_skill_upload.py::test_delete_missing_is_404_not_silent_ok'),

    # ══ V2 · 同版本号的内容不许改（内容指纹）══
    # 设计稿 ⇒ `docs/archive/agent-version-distribution-design.md` §4.2.1 的 J1~J5 表，
    # **一条性质一个变异**。
    (('V1 【整道闸删掉】同 id 同版本换了正文也照装（`agent_turns.skill_versions`'
      ' 按版本号归类的样本静默混进两套正文）'),
     'src/octoever/agent/skills/uploaded.py',
     # ⚠️ 锚是**这一行**（2026-10-05 加了 `incoming_version is not None` 那半句，
     # ⛔ 不是 `fields["version"]` 了）—— 全量跑到 V1/V2 才现形：它们一时成了
     # **空操作**（"原文校验不过：一次都没出现"），而 --only 单跑那两条是**看不出来**的。
     '        if incoming_version is not None and installed_version == incoming_version:',
     '        if False:',
     'tests/test_agent_skill_upload.py::test_same_version_different_content_is_refused'),
    ('V2 【判据写成"摘要不同就拒"】版本升了也装不进去 ⇒ 版本号变摆设、技能永远改不动',
     'src/octoever/agent/skills/uploaded.py',
     '        if incoming_version is not None and installed_version == incoming_version:',
     '        if installed_digest is not None:',
     'tests/test_agent_skill_upload.py::test_same_id_with_a_bumped_version_installs'),
    (('V3 【摘要掺进 zip 的写入顺序】同一份内容换一种打包方式就认不出 ⇒ '
      '一模一样的包今天装得进去、明天装不进去'),
     'src/octoever/agent/skills/uploaded.py',
     '    for name, data in sorted(pairs, key=lambda kv: kv[0]):',
     '    for name, data in pairs:',
     'tests/test_agent_skill_upload.py::test_换一种打包方式摘要不变'),
    ('V4 【fail-open 改成 fail-closed】盘上那条技能一旦坏掉就永远修不好（连覆盖都装不进去）',
     'src/octoever/agent/skills/uploaded.py',
     '        except (SkillInstallError, OSError):',
     '        except (SkillInstallError, OSError):\n            raise',
     'tests/test_agent_skill_upload.py::test_a_corrupt_installed_dir_can_still_be_overwritten'),
    # ⚠️ 这一条两侧**不对称**：只把盘上那份的 `SKILL.md` 摘出摘要，传入的那份仍算它
    # ⇒ 摘要**永远不相等** ⇒ 连"一字未改地重装"都被拒。
    # 🔴 **它红的是 J3（幂等），⛔ 不是 J1（换了正文要拒）** —— 因为 J1 本来就
    # `pytest.raises`，摘要永不等只会让它**照样绿**。这正是「红得对」要看
    # **是哪一条红**、⛔ 不能只数"红了几条"的现场。
    # 顺带钉住：两侧**必须同源**（`content_digest` / `dir_digest` 共用 `_digest_of`）。
    ('V5 【盘上那份的 SKILL.md 不计入摘要】两侧不同源 ⇒ 摘要永远不等 ⇒ 连一字未改地重装都拒',
     'src/octoever/agent/skills/uploaded.py',
     '        if not p.is_file():',
     '        if not p.is_file() or p.name == zipguard.SKILL_FILE:',
     'tests/test_agent_skill_upload.py::test_same_version_same_content_reinstalls'),

    # ══ V3 · 导出（round-trip）══
    # 设计稿 ⇒ §4.3.1。⚠️ 判据的形状是 `dir_digest` 相等，⛔ **不是** zip 字节相等
    # —— 下面三条变异都是"字节还在、但那份字节装不回原样"的现场。
    (('E1 【直接把盘上目录打一遍就返回】盘上的 `.DS_Store` 混进包 ⇒ '
      '导出的包比盘上多一个条目，再装回去时它又被跳过 ⇒ round-trip 静默对不上'),
     'src/octoever/admin/agent_skill_routes.py',
     '        content=out.getvalue(),',
     '        content=candidate,',
     'tests/test_agent_skill_upload.py::test_export_does_not_carry_disk_junk_into_the_pack'),
    (('E2 【arcname 取文件名而不是相对路径】`references/a.md` 被压成 `a.md` ⇒ '
      '附件在装回去时改了地方（同名两条还会静默盖成一条）'),
     'src/octoever/admin/agent_skill_routes.py',
     '            zf.write(p, arcname=str(p.relative_to(root)).replace("\\\\", "/"))',
     '            zf.write(p, arcname=p.name)',
     'tests/test_agent_skill_upload.py::test_export_round_trip_is_digest_identical'),
    (('E3 【服务端的坏形状回 400】把"盘上那条技能不合法了"说成"你传错了" ⇒ '
      '真正要修的那条坏数据没有任何人去看'),
     'src/octoever/admin/agent_skill_routes.py',
     ('            status_code=500,\n'
      '            detail=f"技能 {skill_id!r} 在盘上的形状无法导出（装不回去的包不发）：{e}"'),
     ('            status_code=400,\n'
      '            detail=f"技能 {skill_id!r} 在盘上的形状无法导出（装不回去的包不发）：{e}"'),
     'tests/test_agent_skill_upload.py::test_export_of_a_broken_dir_is_500_not_a_pack_that_cannot_be_installed'),
    # ══ 🆕 2026-10-05：单层包裹 · `id` / `version` 可为空 ══
    (('N1 【单层包裹收下了却没剥】条目带着 `pkg/` 前缀一路写盘 ⇒ `load_skill` 与 '
      '`read_skill_file` 按 `skill.root` 解析全部落空，而**安装那一刻一声不响**'),
     'src/octoever/agent/skills/zipguard.py',
     ('    cut = len(top) + 1\n'
      '    return [Entry(name=e.name[cut:], data=e.data) for e in entries], top'),
     '    return list(entries), top',
     'tests/test_agent_skill_upload.py::test_single_root_folder_is_accepted_and_actually_stripped'),
    ('N2 【两个顶层目录也照剥】替用户猜"哪一个是技能根"：猜错了就是把 A 的正文装在 B 的名字下',
     'src/octoever/agent/skills/zipguard.py',
     ('    if len(tops) != 1:\n'
      '        return entries, None'),
     '    if False:\n        return entries, None',
     'tests/test_agent_skill_upload.py::test_single_root_is_not_stripped_when_ambiguous'),
    (('N3 【根上混着同名条目时也剥】`pkg.md` 减去 `pkg.md/` 这一截 ⇒ 造出**空条目名**，'
      '一路走到 `extract` 的写盘那一步'),
     'src/octoever/agent/skills/zipguard.py',
     ('    if any(len(PurePosixPath(e.name).parts) == 1 for e in entries):\n'
      '        return entries, None'),
     '    if False:\n        return entries, None',
     'tests/test_agent_skill_upload.py::test_single_root_is_not_stripped_over_a_same_named_root_entry'),
    (('N4 【id 派生只看 name、不看包名】`dbs-xhs-title/` 这类包推不出 id ⇒ '
      '用户拿到的仍是"缺 id"，而文件夹名这个最自然的来源从没被试过'),
     'src/octoever/agent/skills/uploaded.py',
     '        sid = _slug_id(id_fallback) or _slug_id(name)',
     '        sid = _slug_id(name)',
     'tests/test_agent_skill_upload.py::test_id_is_derived_from_the_pack_folder_then_the_name'),
    (('N5 🔴【V2 闸把"两边都没写版本号"判成**同一版**】两次都是 `None` ⇒ `None == None` 为真 ⇒ '
      '**第二次上传（内容已改）反而被拒**，方向与设计完全相反'),
     'src/octoever/agent/skills/uploaded.py',
     '        if incoming_version is not None and installed_version == incoming_version:',
     '        if installed_version == incoming_version:',
     'tests/test_agent_skill_upload.py::test_unversioned_packs_skip_the_same_version_gate'),
    (('N6 【归因值退回裸 version】未版本化印成 `None+ab12cd34` ⇒ '
      '`agent_turns.skill_versions` 里出现一个不存在的版本号'),
     'src/octoever/agent/skills/uploaded.py',
     # 🆕 归因值后来抽成 `attributed_version()` 的一行 f-string（`ver` 那个中间变量
     # 已经没了）⇒ 锚跟着换。变异语义不变：未版本化时印出字面 `None`。
     '    return f"{skill.version or ATTR_UNVERSIONED}+{build_id(skill)}"\n',
     '    return f"{skill.version}+{build_id(skill)}"\n',
     'tests/test_agent_skill_upload.py::test_unversioned_install_records_an_honest_attribution_key'),
    (('N7 【导出文件名把未版本化印成 `None`】用户拿到 `site_brief-None.zip` —— '
      '把"没写版本号"说成"版本叫 None"'),
     'src/octoever/admin/agent_skill_routes.py',
     "    filename = f\"{skill_id}-{skill.version or 'unversioned'}.zip\"",
     '    filename = f"{skill_id}-{skill.version}.zip"',
     'tests/test_agent_skill_upload.py::test_export_filename_of_an_unversioned_skill_says_unversioned'),
    # ══ 🆕 2026-10-05：容量上限 · 「一次报全」 ══
    (('N8 【只报第一条】把 `_raise_problems` 的合并循环截成 `problems[:1]` ⇒ '
      '回到"改一个、传一次、再被拒下一个"：实测一个 377 条目的包里有 245 个 `.ts`，那就是 245 轮'),
     'src/octoever/agent/skills/zipguard.py',
     ('    groups: dict[str, list[str | None]] = {}\n'
      '    for head, detail in problems:\n'
      '        groups.setdefault(head, []).append(detail)'),
     ('    groups: dict[str, list[str | None]] = {}\n'
      '    for head, detail in problems[:1]:\n'
      '        groups.setdefault(head, []).append(detail)'),
     'tests/test_agent_skill_upload.py::test_all_problems_are_reported_in_one_go_not_just_the_first'),
    (('N9 🔴【收尾忘了抛】把 `_raise_problems(problems)` 删掉 ⇒ 闸门变成'
      '"报一堆错然后**把包收下**"，而返回值看起来一切正常（那些条目一个都没少）'),
     'src/octoever/agent/skills/zipguard.py',
     '    _raise_problems(problems)\n    return entries',
     '    return entries',
     'tests/test_agent_skill_upload.py::test_collecting_problems_did_not_turn_rejection_into_acceptance'),
    (('N10 【总量超了不停读】闸门说了"超了"却接着把整包读完 —— 那正是这个内存闸门要挡的事；'
      '表现为后面每条都再撞一次闸、收集条数变多'),
     'src/octoever/agent/skills/zipguard.py',
     '                stop_reading = True\n                continue',
     '                stop_reading = stop_reading\n                continue',
     'tests/test_agent_skill_upload.py::test_total_cap_stops_reading_at_the_first_overrun'),
    (('N11 【容量上限被改回 2MB】拍板依据（实测社区包 7.18MB / 15.58MB）就白测了 —— '
      '其余容量用例全用常量自己构造越界，常量怎么改都照样绿'),
     'src/octoever/agent/skills/zipguard.py',
     'MAX_UPLOAD_BYTES = 20 * 1024 * 1024',
     'MAX_UPLOAD_BYTES = 2 * 1024 * 1024',
     'tests/test_agent_skill_upload.py::test_capacity_caps_are_the_agreed_numbers'),
    # ══ 🆕 2026-10-05：`MAX_ENTRIES` 的分母口径 ══
    (('N12 🔴【条目数把**目录条目**算进去】退回 `len(infos)` ⇒ GitHub `-main.zip` 那个形状'
      '（实测 290 条里 99 条是目录）被当成 290 条拒掉，而报错说「条目过多」—— '
      '用户数自己的文件怎么数都数不到 200，只能得出"平台在乱报"'),
     'src/octoever/agent/skills/zipguard.py',
     ('        n_entries = sum(1 for i in infos if not _skipped(i))\n'
      '        if n_entries > MAX_ENTRIES:\n'
      '            _reject(f"包内条目过多：上限 {MAX_ENTRIES}，当前 {n_entries}")'),
     ('        n_entries = len(infos)\n'
      '        if n_entries > MAX_ENTRIES:\n'
      '            _reject(f"包内条目过多：上限 {MAX_ENTRIES}，当前 {n_entries}")'),
     'tests/test_agent_skill_upload.py::test_directory_entries_do_not_count_toward_the_entry_cap'),
    (('N13 🔴【目录条目不再跳过】删掉 `_skipped` 里那条判据 ⇒ 目录条目走到底、按"没有后缀"'
      '被拒（同一个包昨天还装得进来）—— 而它真正要挡的是**写盘**那条：先在盘上造一个'
      '同名文件，后面 `dir/x.md` 再 mkdir 就撞上它，终局是 500 且已写一半'),
     'src/octoever/agent/skills/zipguard.py',
     ('    if info.is_dir() or raw.endswith("/"):\n'
      '        return True\n'
      '    return raw.startswith(_SKIP_PREFIX) or PurePosixPath(raw).name in _SKIP_BASENAMES'),
     '    return raw.startswith(_SKIP_PREFIX) or PurePosixPath(raw).name in _SKIP_BASENAMES',
     'tests/test_agent_skill_upload.py::test_directory_entries_do_not_count_toward_the_entry_cap'),
    # ══ 🆕 2026-10-05：上传时回吐「有几个空间正勾着它」 ══
    #
    # 🔴 挑**统计侧**（而不是路由那行 `"affected_tenants": affected`）是因为这一条
    # 把整个功能一次性打回"从来不报数"：字段还在、形状还是列表、**永远是空的**
    # —— 那正是这条告知最可能的失效形态（没人会去数一个恒为 0 的数）。
    ('N14 🔴【空间引用数】统计那一句恒假 ⇒ `affected_tenants` 永远是空表'
     '（字段还在、200 照旧，而上传侧再也说不出"我改了 N 个空间的行为"）',
     'src/octoever/utils/agent_config_store.py',
     '                if v.strip() == skill_id:',
     '                if False:',
     'tests/test_agent_skill_upload.py::test_upload_reports_which_spaces_have_it_selected'),
]

# ═══════════════════════════════════════════════════════════
#  装置
# ═══════════════════════════════════════════════════════════

MD_OK = """---
id: site_brief
name: 站点简报
description: 按站点汇总最近公告的写法
version: 1.0.0
---

先列站点，再按站点归并。"""


@pytest.fixture(autouse=True)
def _isolated_root(monkeypatch, tmp_path):
    """把 `project_root` 重定向到临时目录。

    🔴 **不重定向的话这些用例会往真实的 `data/default/skills/` 里写**
    （`uploaded.skills_root()` 是运行期解析的）—— 而那是**线上数据目录**，
    且它落在 `/admin/backup` 的作用域里。同 `tests/test_email_scheduler.py:27`
    的做法。
    """
    import octoever.config as _cfg
    monkeypatch.setattr(_cfg.Settings, "project_root", property(lambda self: tmp_path))
    return tmp_path


def _zip(items) -> bytes:
    """造一个 zip。`items` 每项是 `(名字, 内容)` 或 `(名字, 内容, 是否符号链接)`。

    🔴 走 `ZipInfo` 而不是 `writestr(name, data)`：只有前者能设 `external_attr`，
    而那正是**符号链接**在 zip 里的表达（Unix mode 的高 16 位）。
    """
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for it in items:
            name, data = it[0], it[1]
            is_link = len(it) > 2 and it[2]
            if isinstance(data, str):
                data = data.encode("utf-8")
            info = zipfile.ZipInfo(name)
            # 🔴 **必须显式设 `compress_type`**：`ZipInfo()` 的默认是 `ZIP_STORED`，
            # 而 `writestr` 用给的 ZipInfo 时**照它的值走**（不是 ZipFile 的默认）
            # ⇒ 少了这一行，全文件的包都是"存"的、**解压比恒为 1** ——
            # 那条炸弹用例会变成一条"因为别的原因没炸"的**空用例**（我真踩过：它
            # 报的是 DID NOT RAISE，而看起来像闸门坏了）。
            info.compress_type = zipfile.ZIP_DEFLATED
            if is_link:
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(info, data)
    return buf.getvalue()


def _assert_nothing_written() -> None:
    """🔴 两遍法的核心断言：**被拒的包一个字节都不该落盘**。

    ⚠️ 判据是"根目录**根本不存在**"而不是"里面没有那个名字"：`install()` 的
    第一遍**在 `mkdir` 之前**就该抛（`uploaded.install` 的顺序），所以连
    技能根目录本身都不该被建出来。放宽成"某几个名字不在"会漏掉
    「目录建了、文件写了一半」那种半装态。
    """
    root = uploaded.skills_root()
    assert not root.exists(), f"被拒的包居然动了盘：{list(root.iterdir()) if root.exists() else ''}"


# ═══════════════════════════════════════════════════════════
#  1. zip 形状与解压安全（zipguard）—— R-2 逐个条目
# ═══════════════════════════════════════════════════════════

def test_happy_path_passes():
    """正例先立：下面每一条拒绝才有判别力（否则"全拒"也能全绿）。"""
    entries = zipguard.read_pack(_zip([("SKILL.md", MD_OK), ("references/x.md", "参考")]))
    assert [e.name for e in entries] == ["SKILL.md", "references/x.md"]


@pytest.mark.parametrize("bad", [
    "../evil.md",              # zip-slip（父目录）
    "a/../../evil.md",         # 藏在中间的那次穿越
    "/etc/evil.md",            # 绝对路径
    "a//evil.md",              # 未规范化：验的名字 ≠ 写盘的名字
    "./evil.md",               # 同上
    "a\\evil.md",              # Windows 造包
])
def test_bad_paths_are_rejected(bad):
    """🔴 路径闸门。**按层级判**，⛔ 不是字符串前缀 ——
    restore 2026-09-26 那条真事就是前缀判定放过了 `data/default_evil`。
    `a//evil.md` 那条守的是"验的串与写的串必须是同一个"。
    """
    with pytest.raises(zipguard.SkillPackError):
        zipguard.read_pack(_zip([("SKILL.md", MD_OK), (bad, "x")]))


def test_nul_in_a_name_is_neutralised_by_the_stdlib():
    """🔴 NUL 截断（`evil.md\\x00.sh` ⇒ 有人以为能骗过后缀白名单）。

    ⚠️ **`zipguard._check_name` 里那道 `\\x00` 判据今天够不到** —— 本用例先把这个
    事实钉住：CPython 的 `zipfile` 会在 NUL 处截断，于是名字退化成 `evil.md`
    （一个白名单内的、无害的名字）。⇒ 那道判据是**纵深防御**，不是活闸门；
    ⛔ 别因为"它从来不红"就把它当成已验过的安全门，**也别**因为够不到就删掉：
    上传面吃的是**任意字节**，换一个 zip 读实现它就可能到得了。
    """
    entries = zipguard.read_pack(_zip([("SKILL.md", MD_OK), ("evil.md\x00.sh", "x")]))
    assert [e.name for e in entries] == ["SKILL.md", "evil.md"]


def test_symlink_is_rejected():
    """🔴 符号链接。放进去等于给 S6′ 的读附件开一条**任意文件读**
    （解出来一个指向 `/etc/passwd` 的条目，然后被当"附件"读进模型上下文）。"""
    with pytest.raises(zipguard.SkillPackError, match="符号链接"):
        zipguard.read_pack(_zip([("SKILL.md", MD_OK), ("refs.md", "../../etc/passwd", True)]))


def test_nested_zip_is_rejected_even_with_a_whitelisted_suffix():
    """🔴 嵌套 zip。后缀是 `.md`（**白名单内的**）—— 所以这条只能靠**魔数**挡住，
    按后缀判的闸门对它完全没作用。放进去 = 绕开上面**全部**闸门。"""
    inner = _zip([("SKILL.md", MD_OK)])
    with pytest.raises(zipguard.SkillPackError, match="嵌套 zip"):
        zipguard.read_pack(_zip([("SKILL.md", MD_OK), ("bundle.md", inner)]))


@pytest.mark.parametrize("name", ["evil.exe", "evil.so", "evil", "evil.md.exe"])
def test_suffix_whitelist(name):
    """🔴 类型白名单是**白名单**：黑名单挡不住改后缀，而这是"字节要不要进
    模型上下文"的入口。不带后缀的名字一律拒（最容易藏东西的形状）。"""
    with pytest.raises(zipguard.SkillPackError):
        zipguard.read_pack(_zip([("SKILL.md", MD_OK), (name, "x")]))


def test_duplicate_entries_are_rejected():
    """🔴 重名条目：zip 允许同名，`extract` 会**后写覆盖先写**，而没人知道。
    放行的表现是"包里那份内容不见了"，且**没有任何红灯**。"""
    with pytest.raises(zipguard.SkillPackError, match="重名"):
        zipguard.read_pack(_zip([("SKILL.md", MD_OK), ("references/a.md", "1"),
                                 ("references/a.md", "2")]))


def test_too_many_entries():
    items = [("SKILL.md", MD_OK)]
    items += [(f"references/{i}.md", "x") for i in range(zipguard.MAX_ENTRIES + 5)]
    with pytest.raises(zipguard.SkillPackError, match="条目过多"):
        zipguard.read_pack(_zip(items))


def test_directory_entries_do_not_count_toward_the_entry_cap():
    """🔴 2026-10-05 **口径订正**：`MAX_ENTRIES` 的分母是**要处理的条目**，
    ⛔ 不是 `len(infolist())` —— 目录条目不算。

    现场：`zip -r` / GitHub 的 `-main.zip` 造的包里三成是目录条目（实测
    `dbskill-main`：290 条里 **99 条是目录**）。旧口径把它当成"290 条"拒掉，
    而报错说的是「条目过多」—— 用户数自己的文件怎么数都数不到 200，
    唯一能得出的结论是"平台在乱报"。
    """
    n = zipguard.MAX_ENTRIES - 1
    items = [("SKILL.md", MD_OK)]
    # 真包就是这个形状：每条文件前面先来一条目录条目。
    for i in range(n):
        items.append((f"references/d{i}/", ""))
        items.append((f"references/d{i}/f.md", "x"))
    entries = zipguard.read_pack(_zip(items))
    # 目录条目**一条都没进** `entries`（它们本来就该被跳过），而包**收下了**。
    assert [e.name for e in entries if e.name.endswith("/")] == []
    assert len(entries) == 1 + n


def test_too_many_entries_still_bites_when_the_dirs_are_backed_by_real_files():
    """上面那条的**反面**：目录条目不算数 ≠ 这道闸门不设限。

    ⚠️ 缺了它，**把整道闸门删掉**也照样全绿 —— 上面那条只证得了"收下了"。
    """
    items = [("SKILL.md", MD_OK)]
    items += [(f"references/d{i}/", "") for i in range(zipguard.MAX_ENTRIES + 5)]
    items += [(f"references/{i}.md", "x") for i in range(zipguard.MAX_ENTRIES + 5)]
    with pytest.raises(zipguard.SkillPackError, match="条目过多"):
        zipguard.read_pack(_zip(items))


def test_single_entry_too_large():
    """单文件上限。⚠️ 它在**解压比**之前判 —— 所以这条用例**确实**打的是单文件那条闸门
    （见下面 `test_total_uncompressed_budget` 的注释：那条闸门没这么好够到）。"""
    big = "x" * (zipguard.MAX_ENTRY_BYTES + 100)
    with pytest.raises(zipguard.SkillPackError, match="单个文件过大"):
        zipguard.read_pack(_zip([("SKILL.md", MD_OK), ("references/big.md", big)]))


def test_upload_size_cap():
    with pytest.raises(zipguard.SkillPackError, match="过大"):
        zipguard.read_pack(b"x" * (zipguard.MAX_UPLOAD_BYTES + 1))


def test_decompression_ratio_blocks_a_zip_bomb():
    """🔴 ZIP 炸弹。20 万字节的正文压成几百字节 ⇒ 比值远超闸门。

    ⚠️ 那条 `len(content) > 1024` 的前置条件**必须**被满足才走得到这个分支
    （见 `zipguard` 里它的理由：小包上判比值是**误伤**）。所以这里特意塞了一个
    **不可压缩**的 3KB 条目把上传包撑过 1024 字节 —— 少了它，本用例会变成
    一条"因为另一个原因通过"的空用例（我先写错过一次）。
    """
    import os
    bomb = "a" * 200_000
    with pytest.raises(zipguard.SkillPackError, match="解压比异常"):
        zipguard.read_pack(_zip([("SKILL.md", MD_OK),
                                 ("references/pad.md", os.urandom(3000)),
                                 ("references/big.md", bomb)]))


def test_total_uncompressed_budget(monkeypatch):
    """🔴 **解压总量**闸门。

    ⚠️ 这条必须**改小常量**才够得到，而那不是偷懒 —— 是常数之间的一条真实关系：
    比值闸门（`entry > upload × 20`）对高度可压缩的包**先于**总量闸门触发，
    所以"天然构造"的包几乎总在比值那关就被拦下。总量闸门真正覆盖的是
    **比值落在 4~20 之间**的那一段（技能包是 markdown，正好在这一段）。
    三个常量（20MB / 48MB / ×20）里，48MB 这个数只有在这条用例的形状下才生效 ⇒
    ⛔ 别把这条用例删掉当成"重复覆盖"。
    """
    monkeypatch.setattr(zipguard, "MAX_TOTAL_UNCOMPRESSED", 1000)
    monkeypatch.setattr(zipguard, "MAX_ENTRY_BYTES", 10 ** 9)
    monkeypatch.setattr(zipguard, "MAX_UPLOAD_BYTES", 10 ** 9)
    monkeypatch.setattr(zipguard, "MAX_DECOMPRESSION_RATIO", 10 ** 9)
    monkeypatch.setattr(zipguard, "MAX_ENTRIES", 10 ** 9)
    items = [("SKILL.md", MD_OK)] + [(f"references/{i}.md", "y" * 400) for i in range(4)]
    with pytest.raises(zipguard.SkillPackError, match="总量过大"):
        zipguard.read_pack(_zip(items))


def test_not_a_zip_is_a_human_error():
    """🔴 乱码 / 改后缀的 .docx ⇒ **人话**，⛔ 不是 `BadZipFile` 冒泡成 500。
    先例逐字同构：`admin/routes.py:569-573`。"""
    with pytest.raises(zipguard.SkillPackError, match="有效的 ZIP"):
        zipguard.read_pack(b"not a zip at all, just text")


def test_empty_upload():
    with pytest.raises(zipguard.SkillPackError, match="空的"):
        zipguard.read_pack(b"")


def test_missing_skill_md():
    with pytest.raises(zipguard.SkillPackError, match="SKILL.md"):
        zipguard.read_pack(_zip([("references/a.md", "x")]))


def test_macos_junk_is_skipped_not_rejected():
    """🔴 macOS 的 `zip -r` **必然**带 `__MACOSX/._SKILL.md` 与 `.DS_Store`，
    而 `.DS_Store` **没有后缀** ⇒ 按白名单会被拒。

    这条用例挡的是"安全加固把正常路径也堵死"：**每一个 Mac 用户第一次上传都失败**，
    而理由看起来像"你的包里有非法文件"。⇒ 必须是**跳过**，不是拒绝。
    """
    entries = zipguard.read_pack(_zip([
        ("SKILL.md", MD_OK), ("__MACOSX/._SKILL.md", "junk"),
        (".DS_Store", "\x00\x01"), ("Thumbs.db", "x"),
    ]))
    assert [e.name for e in entries] == ["SKILL.md"]


# ═══════════════════════════════════════════════════════════
#  2. frontmatter 窄解析器
# ═══════════════════════════════════════════════════════════

def test_frontmatter_scalars_and_lists():
    fields, body = frontmatter.split(
        "---\nid: a\nrequires_modules: [nl2sql, crawl]\n---\n正文\n")
    assert fields["id"] == "a"
    assert frontmatter.as_list(fields["requires_modules"]) == ["nl2sql", "crawl"]
    assert frontmatter.as_list("nl2sql") == ["nl2sql"]
    assert body == "正文\n"


def test_frontmatter_strips_quotes_but_does_not_infer_types():
    """🔴 ⛔ **不做类型推导**：`true` / `1.0` 全是字符串。推导出来的布尔与
    字符串在下一层比 `==` 时"看着一样、行为不同"，那是最难查的一类错。"""
    fields, _ = frontmatter.split('---\nid: "a"\nversion: 1.0.0\n---\n')
    # ⚠️ `split()` 回的是**原始串**（带引号），剥引号是 `as_scalar` 的事 ——
    # 本模块不认识哪个键该是什么形状，那是调用方的判断。
    assert fields["id"] == '"a"'
    assert frontmatter.as_scalar(fields["id"]) == "a"
    assert frontmatter.as_scalar(fields["version"]) == "1.0.0"
    assert isinstance(frontmatter.as_scalar(fields["version"]), str)


@pytest.mark.parametrize("text,reason", [
    ("id: a\n---\n", "没有开头定界"),
    ("---\nid: a\n", "没有闭合"),
    ("---\nid: a\n- b\n---\n", "YAML 的列表项语法"),
    ("---\nid: a\n  nested: b\n---\n", "嵌套"),
    ("---\nid: a\nid: b\n---\n", "重复键"),
    ("---\nid:\n---\n", "空值（多行取值）"),
    ("---\n\n---\n", "空 frontmatter"),
])
def test_frontmatter_rejects_anything_beyond_the_narrow_grammar(text, reason):
    """🔴 这不是"格式挑剔"：上面每一条都是 **YAML 的合法写法**，而本解析器
    **不实现**它们。静默当成字符串的表现是"包里写了、但没生效"，
    而用户看到的是"装成功了"（`skill_packs/manifest.py` 同一条纪律）。"""
    with pytest.raises(frontmatter.FrontmatterError):
        frontmatter.split(text)


# ═══════════════════════════════════════════════════════════
#  3. install / scan / uninstall
# ═══════════════════════════════════════════════════════════

def test_install_then_scan_and_uninstall():
    skill = uploaded.install(_zip([("SKILL.md", MD_OK), ("references/x.md", "参考")]))
    assert skill.id == "site_brief"
    assert skill.drive_mode == "prompt"
    assert skill.files == ("references/x.md",)
    assert "先列站点" in skill.body

    got = uploaded.get("site_brief")
    assert got is not None and got.version == "1.0.0"

    assert uploaded.uninstall("site_brief") is True
    assert uploaded.get("site_brief") is None
    assert uploaded.uninstall("site_brief") is False


def test_drive_mode_defaults_to_prompt_when_absent():
    """拍板 5：**缺键 = `prompt`**。⛔ 不是靠 body 里有没有某个标题推断 ——
    那不可判定，且同一份 md 换个标题就换模式而没有任何红灯。"""
    md = MD_OK.replace("drive_mode", "")  # MD_OK 本来就没写
    assert "drive_mode" not in md
    assert uploaded.install(_zip([("SKILL.md", md)])).drive_mode == "prompt"


def test_uploaded_staged_is_refused_in_v1():
    """拍板 6：上传的包**第一版只支持 `prompt`**。
    `staged` 要结构化 steps + 窄取值域谓词，塞进 markdown 等于再设计一套语法。"""
    md = MD_OK.replace("version:", "drive_mode: staged\nversion:")
    with pytest.raises(uploaded.SkillInstallError, match="只支持"):
        uploaded.install(_zip([("SKILL.md", md)]))


def test_unknown_frontmatter_key_is_refused():
    md = MD_OK.replace("version:", "on_install: import os\nversion:")
    with pytest.raises(uploaded.SkillInstallError, match="不认识的键"):
        uploaded.install(_zip([("SKILL.md", md)]))


def test_missing_required_key_is_refused():
    md = """---
id: site_brief
name: 站点简报
---

正文"""
    with pytest.raises(uploaded.SkillInstallError, match="缺键"):
        uploaded.install(_zip([("SKILL.md", md)]))


def test_bad_id_shape_is_refused():
    md = MD_OK.replace("id: site_brief", "id: Site-Brief")
    with pytest.raises(uploaded.SkillInstallError, match="id 形状"):
        uploaded.install(_zip([("SKILL.md", md)]))


def test_description_over_cap_is_refused():
    """🔴 这条是**成本闸门**而不是格式检查：名片是**常驻** system 的那一行
    （先例 `mcp_ext_description_max = 1500`）。"""
    md = MD_OK.replace("description: 按站点汇总最近公告的写法",
                       "description: " + "很" * (uploaded.MAX_DESCRIPTION_CHARS + 1))
    with pytest.raises(uploaded.SkillInstallError, match="description 超过"):
        uploaded.install(_zip([("SKILL.md", md)]))


def test_body_over_cap_is_refused():
    """正文比名片长得多是对的（名片常驻、正文按需），但"按需"**不等于没有界**。"""
    md = MD_OK + "\n" + "字" * (uploaded.MAX_BODY_CHARS + 1)
    with pytest.raises(uploaded.SkillInstallError, match="正文超过"):
        uploaded.install(_zip([("SKILL.md", md)]))


def test_unknown_requires_module_is_refused():
    md = MD_OK.replace("version:", "requires_modules: [nosuchmodule]\nversion:")
    with pytest.raises(uploaded.SkillInstallError, match="未知模块"):
        uploaded.install(_zip([("SKILL.md", md)]))


def test_colliding_with_a_builtin_id_is_refused():
    """🔴 **与 `platform` 注册表撞 id 必须在写面挡住。**

    合并之后 `{**platform, **uploaded}` 会让**后写的那张表静默赢**，而
    `registry._assert_disjoint()` 只查「方案∩流程」那一对、**看不见这一对**。
    ⇒ 闸门只能放在这里（写面），⛔ 不能留给"合并时靠顺序决定谁赢"。
    """
    from octoever.agent.skills.prompt import SCENARIOS
    builtin_id = next(iter(SCENARIOS))
    md = MD_OK.replace("id: site_brief", f"id: {builtin_id}")
    with pytest.raises(uploaded.SkillInstallError, match="与平台内置的技能重名"):
        uploaded.install(_zip([("SKILL.md", md)]))
    _assert_nothing_written()


def test_reinstall_without_overwrite_is_refused():
    uploaded.install(_zip([("SKILL.md", MD_OK)]))
    with pytest.raises(uploaded.SkillInstallError, match="已经装过"):
        uploaded.install(_zip([("SKILL.md", MD_OK)]))
    # ⚠️ 这一条**不能**断言"什么都没写"—— 上一行的包是**合法**的，
    # 它被拒只是因为已经装过。断言要落在"原来那份还在"。
    assert uploaded.get("site_brief") is not None


def test_reinstall_with_overwrite_does_not_leave_stale_attachments():
    """🔴 **重传 = 整体替换，⛔ 不是原地覆盖。**

    原地覆盖会让上一版里**已被删掉的附件留在盘上** —— 而 S6′ 的读附件是
    **按目录扫**的 ⇒ 模型还能读到那个"已经删了"的文件。一条静默的、跨一次上传的残留。
    """
    uploaded.install(_zip([("SKILL.md", MD_OK), ("references/old.md", "旧的")]))
    assert (uploaded.skills_root() / "site_brief" / "references" / "old.md").exists()

    # ⚠️ **换内容就必须换版本**（2026-10-04 批 13 · V2 内容指纹）：
    # 本用例守的是「重传 = 整体替换」，而"同 id 同版本换内容"那条路
    # **按设计已经装不进去了**（`test_same_version_different_content_is_refused`）。
    # ⛔ 别把版本改回 1.0.0 —— 那会让本用例红在一个与它毫无关系的闸门上。
    uploaded.install(
        _zip([("SKILL.md", MD_OK.replace("version: 1.0.0", "version: 1.0.1")),
              ("references/new.md", "新的")]),
        overwrite=True)
    skill = uploaded.get("site_brief")
    assert skill is not None and skill.files == ("references/new.md",)
    assert not (uploaded.skills_root() / "site_brief" / "references" / "old.md").exists()


def test_install_failure_leaves_nothing_on_disk(monkeypatch):
    """🔴 两遍法的契约：**报错了应该什么都没变**（先例 `restore_data` 抬头）。
    这里让**第二遍**（写盘）中途炸 —— 那正是"先校验后写"要防的形状。"""
    def _boom(entries, dest):
        raise OSError("磁盘满了")
    monkeypatch.setattr(zipguard, "extract", _boom)
    with pytest.raises(OSError):
        uploaded.install(_zip([("SKILL.md", MD_OK)]))
    root = uploaded.skills_root()
    assert not (root / "site_brief").exists()
    assert [p.name for p in root.iterdir()] == [], "临时目录没被清掉"


def test_uninstall_refuses_a_path_traversal_id():
    """🔴 `uninstall` 的名字里的 `/` 会让 `root / skill_id` 跑到根目录**外面**去
    —— 而这是一个"删目录"的入口。`_ID_RE` 是那条路上**唯一**的闸门。"""
    uploaded.install(_zip([("SKILL.md", MD_OK)]))
    assert uploaded.uninstall("../site_brief") is False
    assert uploaded.uninstall("site_brief/../site_brief") is False
    assert uploaded.get("site_brief") is not None


def test_max_skills_quota(monkeypatch):
    monkeypatch.setattr(uploaded, "MAX_SKILLS", 1)
    uploaded.install(_zip([("SKILL.md", MD_OK)]))
    md = MD_OK.replace("id: site_brief", "id: other_one")
    with pytest.raises(uploaded.SkillInstallError, match="上限"):
        uploaded.install(_zip([("SKILL.md", md)]))


def test_broken_dir_becomes_a_problem_not_an_exception():
    """🔴 单个坏目录**只跳过 + 记问题**，⛔ 不整体抛 —— 一个手工塞进去的坏目录
    不该让整个 agent 起不来。但**必须看得见**：静默跳过 = "传过了但列表里没有"
    没有任何解释（同 `catalog()` 里 `unknown_ids` 的理由）。"""
    root = uploaded.skills_root()
    root.mkdir(parents=True)
    (root / "broken").mkdir()
    (root / "broken" / "SKILL.md").write_text("这不是 frontmatter", encoding="utf-8")

    res = uploaded.scan()
    assert res.skills == {}
    assert len(res.problems) == 1 and res.problems[0]["dir"] == "broken"
    assert "frontmatter" in res.problems[0]["reason"]


def test_dir_name_must_match_the_frontmatter_id():
    """🔴 目录名与 `SKILL.md` 里的 id 不一致 ⇒ **当场响**，⛔ 不能"以某一个为准"
    —— 那会让 `get(sid)` 与界面上列出的 id 指向不同的东西。"""
    d = uploaded.skills_root() / "wrong_name"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(MD_OK, encoding="utf-8")
    res = uploaded.scan()
    assert res.skills == {}
    assert "不一致" in res.problems[0]["reason"]


def test_scan_without_a_root_is_empty_not_an_error():
    """没装过任何技能是**正常态**。"""
    res = uploaded.scan()
    assert res.skills == {} and res.problems == ()


# ═══════════════════════════════════════════════════════════
#  4. 管理端点（超管门 + 400 而不是 500）
# ═══════════════════════════════════════════════════════════

@pytest.fixture
def _jwt_secret():
    import octoever.config as _config
    _config.settings.jwt_secret = "test-secret-for-skill-upload-0123456789"
    yield
    _config.settings.jwt_secret = ""


def _client(role: str = "super_admin", user: str = "skill_root") -> TestClient:
    """造一个已鉴权的客户端。

    🔴 **必须先在 `UserStore` 里建出这行用户**：管理面的鉴权不只验签，
    还要看用户存不存在/是否停用 —— 只签一个 token 会拿到 **401**，
    而 401 会让下面每条端点用例都变成"因为别的原因通过"的空用例
    （同 `tests/test_agent_stats.py:536-539` 的做法）。
    """
    from octoever.auth.jwt_handler import create_token
    from octoever.auth.user_store import UserStore
    from octoever.main import app
    UserStore().create(user, "Skill@12345", "default", role=role)
    return TestClient(app, headers={
        "Authorization": f"Bearer {create_token(user, 'default', role)}"})


BASE = "/api/v1/admin/agent/skills"


def test_endpoints_require_super_admin(_jwt_secret):
    """🔴 "谁能上传 = 谁能改模型行为"（设计稿 §8 拍板 3）。

    ⚠️ **判别力两侧都要有**：analyst 假、super_admin 真。只断言假的那半边的话，
    一个把端点整段写错的实现（比如路径打错）也能全绿。
    ⚠️ 两个角色的**用户名必须不同**：`UserStore().create` 撞名会抛
    `UNIQUE constraint failed`，而那个异常看起来像"鉴权坏了"。
    """
    analyst = _client(role="analyst", user="skill_viewer")
    assert analyst.get(BASE).status_code == 403
    assert analyst.post(
        f"{BASE}/upload", files={"file": ("a.zip", _zip([("SKILL.md", MD_OK)]))}
    ).status_code == 403
    assert analyst.delete(f"{BASE}/site_brief").status_code == 403
    assert _client().get(BASE).status_code == 200


def test_upload_list_delete_roundtrip(_jwt_secret):
    c = _client()
    r = c.post(f"{BASE}/upload", files={"file": ("a.zip", _zip([("SKILL.md", MD_OK)]))})
    assert r.status_code == 200, r.text
    assert r.json()["skill"]["id"] == "site_brief"

    listed = c.get(BASE).json()
    assert [s["id"] for s in listed["skills"]] == ["site_brief"]
    assert listed["max_skills"] == uploaded.MAX_SKILLS

    assert c.delete(f"{BASE}/site_brief").status_code == 200
    assert c.get(BASE).json()["skills"] == []


def test_upload_reports_which_spaces_have_it_selected(_jwt_secret):
    """🔴 「我覆盖了一下」与「我改了 N 个空间的模型行为」**不是同一句话**。

    守的是上传侧的**告知**：同 id 的包一装，勾着它的空间下一步就用上这份新内容
    （正文进的是它们的 `messages[0]`），而此前这一面**没有任何读口**
    —— `uploaded.uninstall` 刻意不看引用面，于是"有几个空间在用"无处可问。

    ⚠️ 两种情形**共用**这一个数，本用例覆盖的是情形 ②：盘上本来没有这条、
    而空间侧还留着 id ⇒ 重装即**恢复**挂载。那一步正是覆盖勾选框**没勾**的时候
    （第一次装完删掉、再传一次），也是整条链上**没有任何人同意过**的一步。

    ⚠️ 卸载之后那个数**必须还在**（空间侧的 id 不会跟着消失）—— 这就是"重装即恢复"
    的来源。把它写成"卸载时顺手清掉"的实现会在这里红。
    """
    from octoever.models.base import get_meta_session
    from octoever.models.core import Tenant
    from octoever.utils.agent_config_store import get_agent_config_store

    session = get_meta_session()
    try:
        session.add(Tenant(tenant_id="space_a", name="space_a", database_url=""))
        session.add(Tenant(tenant_id="space_b", name="space_b", database_url=""))
        session.commit()
    finally:
        session.close()
    store = get_agent_config_store()
    store.set_uploaded_skill_ids("space_a", ["site_brief", "other"])
    store.set_uploaded_skill_ids("space_b", ["other"])      # 没勾它 ⇒ 不该出现

    c = _client()
    r = c.post(f"{BASE}/upload", files={"file": ("a.zip", _zip([("SKILL.md", MD_OK)]))})
    assert r.status_code == 200, r.text
    assert r.json()["affected_tenants"] == ["space_a"]

    assert c.delete(f"{BASE}/site_brief").status_code == 200
    r2 = c.post(f"{BASE}/upload", files={"file": ("a.zip", _zip([("SKILL.md", MD_OK)]))})
    assert r2.status_code == 200, r2.text
    assert r2.json()["affected_tenants"] == ["space_a"], (
        "卸载**不清**空间侧的 id ⇒ 重装就是把挂载还回去，这个数必须照旧报出来")


def test_bad_zip_is_400_not_500(_jwt_secret):
    """🔴 包不对是**调用方**的事 ⇒ 400 + 人话。500 会把"你传错了"变成"服务端坏了"。
    先例 `admin/routes.py:569-573`。"""
    r = _client().post(f"{BASE}/upload", files={"file": ("a.zip", b"not a zip")})
    assert r.status_code == 400
    assert "ZIP" in r.json()["detail"]


def test_delete_missing_is_404_not_silent_ok(_jwt_secret):
    """界面上的"删了"与盘上的"没删"必须一致 ⇒ ⛔ 不能静默 200。"""
    assert _client().delete(f"{BASE}/nosuchskill").status_code == 404


def test_list_exposes_problems(_jwt_secret):
    """🔴 盘上有目录却没成为一条技能时，**没有它就没有任何地方看得见**。"""
    root = uploaded.skills_root()
    (root / "broken").mkdir(parents=True)
    (root / "broken" / "SKILL.md").write_text("坏", encoding="utf-8")
    body = _client().get(BASE).json()
    assert body["skills"] == []
    assert body["problems"][0]["dir"] == "broken"


def test_payload_carries_the_content_digest_as_build(_jwt_secret):
    """🆕 2026-10-05（用户：「我觉得版本默认v1.0.0呗……因为现在是空的」）：下发 `build`。

    🔴 **三条性质一起守**：
    ① 未版本化时 `version` 就是 `None`（⛔ **不补一个默认版本号** —— 那是替作者声明
       一件他没声明的事，会把「同版本号内容必须一字不变」那道闸重新武装成最糟的
       形状：改了正文再传，报错让他去升 `SKILL.md` 里的 `version`，而那里没有这一行。
       取舍记在 `uploaded.build_id` 的 docstring）；
    ② `build` 是**内容摘要**，且与 `attributed_version` 的 `+<摘要>` 后缀**逐字相同**
       —— 用户才拿列表里这一栏去对"某次运行到底用的哪份正文"
       （`agent_turns.skill_versions`）。⚠️ 判的是**相等**、⛔ 不是"两边都有值"：
       两处各算各的（哪怕算法一样）迟早会漂；
    ③ 它是**摘要**、⛔ 不是常量也⛔ 不是计数器：内容一改就变（所以原样重传不会变，
       而"每次重传 +1"那种做法会让评估把两份一样的正文当成两版）。
    """
    # ⚠️ `_client()` **只建一次用户**（它内部 `UserStore().create` 撞名会抛
    # UNIQUE constraint，看起来像"鉴权坏了"）⇒ 两次请求**共用一个客户端**。
    client = _client()
    md = "---\nid: brief\nname: 简报\ndescription: 按站点汇总\n---\n\n正文。\n"
    uploaded.install(_zip([("SKILL.md", md)]))

    row = next(s for s in client.get(BASE).json()["skills"] if s["id"] == "brief")
    assert row["version"] is None, "没写 version 的包**如实**就是 None，⛔ 不许被补成 1.0.0"
    on_disk = uploaded.scan().skills["brief"]
    assert row["build"] == uploaded.build_id(on_disk), "下发的必须就是这个包的**内容摘要**"
    assert row["build"] != uploaded.DIGEST_UNKNOWN
    assert uploaded.attributed_version(on_disk).endswith("+" + row["build"]), \
        "两处必须是**同一串**（归因列的后缀 vs 界面上那一栏）"

    uploaded.install(_zip([("SKILL.md", md + "多一句。\n")]), overwrite=True)
    again = next(s for s in client.get(BASE).json()["skills"] if s["id"] == "brief")
    assert again["build"] != row["build"], "正文改了，摘要必须跟着变"


# ═══════════════════════════════════════════════════════════
#  5. 🆕 V2 · 同版本号的内容不许改（内容指纹）
# ═══════════════════════════════════════════════════════════
#
# 设计稿 ⇒ `docs/archive/agent-version-distribution-design.md` §4.2 / §4.2.1。
#
# 守的是一条**今天完全不存在**的判断：`uploaded.install` 的判据原本只有
# `dest.exists()`，同 id **同版本**与**不同版本**走的是同一条分支，`version`
# 从不参与比较 ⇒「改了正文、忘了升版本」**不可能被察觉** —— 而代价是
# `agent_turns.skill_versions` 按版本号归类的历史样本**静默混进两套正文**。
#
# 🔴 本节最贵的一条是 `..._换一种打包方式摘要不变`：指纹算错层（算到 zip 字节流上）
# 的现场是「**一模一样的包，今天装得进去、明天装不进去**」，而它**不报错**。

def _md(version: str, body: str = "先列站点，再按站点归并。") -> str:
    """造一份 `site_brief` 的 SKILL.md（换版本 / 换正文用）。"""
    return (f"---\nid: site_brief\nname: 站点简报\ndescription: 一句话说明\n"
            f"version: {version}\n---\n{body}\n")


def _zip_stored(items) -> bytes:
    """**另一种打包方式**：不压缩、且按给定顺序写。

    ⚠️ 存在的唯一理由是让"摘要算在 zip 字节流上"这个错**红得出来** ——
    同一份逻辑内容，STORED 的字节与 DEFLATED 的字节**逐字节不同**
    （`test_..._换一种打包方式摘要不变` 靠它）。
    """
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        for name, data in items:
            zf.writestr(name, data)
    return buf.getvalue()


def test_same_version_different_content_is_refused():
    """🔴 **本批的头号闸门**：v1.0.0 装过，再传一个 v1.0.0 但**正文改了**的包 ⇒ 拒。

    ⚠️ 判据必须落在**异常消息**上（`match`），⛔ 不能只 `pytest.raises(...)`：
    下面那条"已经装过"的分支抛的是**同一个异常类**，只判类型的话
    **闸门整段删掉也照样绿**（假绿陷阱：断言匹配到了邻居）。
    """
    uploaded.install(_zip([("SKILL.md", _md("1.0.0"))]))
    with pytest.raises(uploaded.SkillInstallError, match="一字不变|已经装过"):
        uploaded.install(_zip([("SKILL.md", _md("1.0.0", "换了一套说法。"))]),
                         overwrite=True)   # ⚠️ 勾了覆盖也**不放行**
    assert uploaded.get("site_brief").body.strip() == "先列站点，再按站点归并。"


def test_same_id_with_a_bumped_version_installs():
    """🔴 反面：**升了版本就该装得进去**（否则闸门变成"永远不许改内容"）。

    这一条钉的是判据里那个 `installed_version == version` 的**与**条件 ——
    写成"摘要不同就拒"会把它打红。
    """
    uploaded.install(_zip([("SKILL.md", _md("1.0.0"))]))
    got = uploaded.install(_zip([("SKILL.md", _md("1.0.1", "换了一套说法。"))]),
                           overwrite=True)
    assert got.version == "1.0.1"
    assert "换了一套说法" in got.body


def test_same_version_same_content_reinstalls():
    """内容一字未改 ⇒ 幂等放行（⛔ 不许误杀）。"""
    uploaded.install(_zip([("SKILL.md", _md("1.0.0"))]))
    uploaded.install(_zip([("SKILL.md", _md("1.0.0"))]), overwrite=True)
    assert uploaded.get("site_brief").version == "1.0.0"


def test_换一种打包方式摘要不变():
    """🔴🔴 **指纹必须算在"解压后的逻辑条目"上，⛔ 不是 zip 字节流上。**

    同一份内容、换一种打包（STORED vs DEFLATED、条目顺序反过来）⇒
    字节流**逐字节不同**，但逻辑内容**一模一样** ⇒ 必须**装得进去**。

    算错层的现场：**一模一样的包，今天装得进去、明天装不进去**，
    而它不报错、不写日志 —— 用户只会觉得"这个平台抽风"。
    """
    uploaded.install(_zip([("SKILL.md", _md("1.0.0")), ("references/a.md", "甲")]))
    # 同一份逻辑内容：范围一样、正文一样，只是**打包方式与顺序**不同
    again = _zip_stored([("references/a.md", "甲"), ("SKILL.md", _md("1.0.0"))])
    got = uploaded.install(again, overwrite=True)
    assert got.files == ("references/a.md",), "换一种打包就不认了 ⇒ 指纹算错了层"


def test_a_corrupt_installed_dir_can_still_be_overwritten():
    """🔴 **判不了就放行**（fail-open）：盘上那条技能**坏了**（缺 `SKILL.md`）
    ⇒ 读不出它的版本 ⇒ **无从比较** ⇒ 照旧允许覆盖修复。

    写成 fail-closed 的现场：**一个坏技能永远修不好**（连覆盖都装不进去），
    而这道闸要保护的是"样本可比"，⛔ 不是"目录完整性"（那是 `scan().problems` 的活）。
    """
    uploaded.install(_zip([("SKILL.md", _md("1.0.0"))]))
    (uploaded.skills_root() / "site_brief" / "SKILL.md").unlink()   # 手工弄坏

    got = uploaded.install(_zip([("SKILL.md", _md("1.0.0", "修好了。"))]), overwrite=True)
    assert "修好了" in got.body


# ═══════════════════════════════════════════════════════════
#  6. 🆕 V3 · 导出（round-trip）
# ═══════════════════════════════════════════════════════════
#
# 设计稿 ⇒ `docs/archive/agent-version-distribution-design.md` §4.3 / §4.3.1 / §4.3.2。
#
# 守的一条**今天完全不存在**的能力：一条技能装进这台机器之后**出不去**
# ⇒ 换一台机器装不回来，改一个字只能靠翻出当初那个原始 zip
# （而它多半已经在某个人的下载目录里烂掉了）。
#
# 🔴 **判据的形状是本节的要害**：`dir_digest(导出前) == dir_digest(传回后)`。
# ⛔ 不是"两次导出的 zip 字节相同" —— zip 里带 mtime，字节本来就会变，
# 拿字节当判据得到的是一条**永远红**或（打了桩之后）**永远绿**的用例。

def _export(c, skill_id: str):
    return c.get(f"{BASE}/{skill_id}/export")


def test_export_round_trip_is_digest_identical(_jwt_secret):
    """🔴🔴 **本批的收官判据**：导出的包**必须能被上传原样吃回去**。

    三步：装 → 导出 → 把导出物**当成一个上传**再装一次 ⇒ 盘上那份的
    `dir_digest` 与导出前**逐字节一致**。

    ⚠️ 第二次装走的是 `install(..., overwrite=True)` 而在**同一个版本号**上 ——
    这条路**恰好是 V2 那道闸门把关的那条** ⇒ 本条用例同时钉住了
    「V2 的摘要对"同一份内容的两种载体（目录 vs zip）"给的是同一个值」。
    若哪天 `dir_digest` 掺进了 mtime 或路径分隔符，**这里会先红**。
    """
    uploaded.install(_zip([("SKILL.md", _md("1.0.0")),
                           ("references/a.md", "甲"), ("notes/b.md", "乙")]))
    root = uploaded.skills_root() / "site_brief"
    before = uploaded.dir_digest(root)

    r = _export(_client(), "site_brief")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"

    back = uploaded.install(r.content, overwrite=True)
    assert back.files == ("notes/b.md", "references/a.md"), \
        "子目录没保住 ⇒ arcname 取的是文件名而不是相对路径"
    assert uploaded.dir_digest(uploaded.skills_root() / "site_brief") == before


def test_export_does_not_carry_disk_junk_into_the_pack(_jwt_secret):
    """🔴 盘上混进的噪音**不许进包**。

    `.DS_Store` 是 Mac 用户 `cd` 进去看一眼就会长出来的东西。`read_pack` 对
    **上传进来的**噪音是「跳过」而不是拒（G6 那条闸门） ⇒ 一个"直接把盘上目录
    打一遍就返回"的实现**不会报错**，只是导出的包**比盘上多一个条目**；
    而那个包再装回去时噪音又被跳过 ⇒ `dir_digest` 静默对不上。
    """
    uploaded.install(_zip([("SKILL.md", _md("1.0.0"))]))
    (uploaded.skills_root() / "site_brief" / ".DS_Store").write_bytes(b"\x00junk")

    r = _export(_client(), "site_brief")
    assert r.status_code == 200, r.text
    assert ".DS_Store" not in zipfile.ZipFile(io.BytesIO(r.content)).namelist()


def test_export_of_a_broken_dir_is_500_not_a_pack_that_cannot_be_installed(_jwt_secret):
    """盘上那条技能里混进了**上传面根本不认**的东西（后缀不在白名单）
    ⇒ **500**，⛔ 不是回一个装着回不去的包。

    🔴 500 而不是 400：错在**服务端**（盘上的形状不合法了），⛔ 不是调用方
    传错了东西 —— 而把它说成 400 的代价是「用户以为是自己按错了按钮」，
    真正要修的那条盘上坏数据**没有任何人去看**。
    """
    uploaded.install(_zip([("SKILL.md", _md("1.0.0"))]))
    # ⚠️ 用**后缀**而不是"删掉 SKILL.md"：后者会让 `scan()` 直接读不出这条技能
    # ⇒ 走到上面的 404 分支去了（工序上更早），那个形状由下一条用例钉。
    (uploaded.skills_root() / "site_brief" / "evil.exe").write_bytes(b"MZ")

    assert _export(_client(), "site_brief").status_code == 500


def test_export_missing_is_404_not_an_empty_pack(_jwt_secret):
    """⛔ 别回一个空 zip：那会让"换机器"的人拿到一个**装不进去的包**，
    而错误信息要等到他在另一台上传时才出现（那时已经离开了这一屏）。

    ⚠️ 盘上有目录、但 `SKILL.md` 被删了时**也走这条路** —— 它在 `scan()` 眼里
    已经不是一条技能，而是一条 `problems`。⇒ 导出面不必单独处理它
    （但 `GET /skills` 必须把它显示出来，那是 U16 那条用例守的）。
    """
    # ⚠️ 一个客户端复用：`_client()` 会往 `UserStore` 建行，
    # 同一个用户名建两次抛 `UNIQUE constraint failed`（同 `:742-743` 那条注）。
    c = _client()
    assert _export(c, "nosuchskill").status_code == 404

    uploaded.install(_zip([("SKILL.md", _md("1.0.0"))]))
    (uploaded.skills_root() / "site_brief" / "SKILL.md").unlink()
    assert _export(c, "site_brief").status_code == 404


def test_export_requires_super_admin(_jwt_secret):
    """导出物是**上传者写进系统提示词的原文** + 全部附件 ⇒ 与读取面同一道门。"""
    analyst = _client(role="analyst", user="skill_exporter")
    assert analyst.get(f"{BASE}/site_brief/export").status_code == 403


# ══════════════════════════════════════════════════════════════
#  🆕 2026-10-05：单层包裹 · `id` / `version` 可为空
#
#  起因是**真实摩擦**（一个真包在这上面卡了两轮）：生态里流通的技能包
#  （Anthropic 那套规范）普遍只有 `name` + `description`，而 macOS 右键
#  「压缩 文件夹」出来的包**必然**多套一层 ⇒ 两样都得人工修才能传。
# ══════════════════════════════════════════════════════════════


def _md_min(name: str = "site-brief", desc: str = "一句话说明",
            body: str = "先列站点，再按站点归并。") -> str:
    """**只有名片两个键**的 SKILL.md —— 缺 `id` 与 `version`（生态里最常见的形状）。"""
    return f"---\nname: {name}\ndescription: {desc}\n---\n{body}\n"


def test_single_root_folder_is_accepted_and_actually_stripped():
    """🔴 「装上了」**不是**判据 —— 要断言那一层**真的被剥了**。

    只看"接受"是**假绿**：条目名带着 `pkg/` 前缀一路写到盘上，而
    `load_skill` / `read_skill_file` 是按 `skill.root` 白名单解析的 ⇒ 全部落空，
    且**安装那一刻一声不响**（这正是本仓最忌的那种静默）。
    """
    entries, folder = zipguard.strip_single_root(
        zipguard.read_pack(_zip([("site-brief/SKILL.md", _md_min()),
                                 ("site-brief/references/a.md", "x")])))
    assert folder == "site-brief"
    assert [e.name for e in entries] == ["SKILL.md", "references/a.md"]


def test_single_root_is_not_stripped_when_ambiguous():
    """两个顶层目录 ⇒ ⛔ **不能**剥：剥了就是平台替用户猜"哪一个是技能根"。"""
    with pytest.raises(zipguard.SkillPackError, match="SKILL.md"):
        zipguard.read_pack(_zip([("a/SKILL.md", _md_min()), ("b/x.md", "x")]))


def test_two_level_nesting_is_still_rejected():
    """只认**一层**。`a/b/SKILL.md` 不收 —— 否则 `docs/old/SKILL.md` 也会混进来。"""
    with pytest.raises(zipguard.SkillPackError, match="SKILL.md"):
        zipguard.read_pack(_zip([("a/b/SKILL.md", _md_min())]))


def test_single_root_is_not_stripped_over_a_same_named_root_entry():
    """根上的文件 `pkg.md` 与目录 `pkg.md/` **同名同前缀** ⇒ ⛔ 不剥。

    🔴 剥了会造出**空条目名**（`pkg.md` 减去 `pkg.md/` 这一截什么都不剩），
    而空名会一路走到 `extract` 的写盘那一步。
    """
    with pytest.raises(zipguard.SkillPackError, match="SKILL.md"):
        zipguard.read_pack(_zip([("pkg.md", "x"), ("pkg.md/SKILL.md", _md_min())]))


def test_id_is_derived_from_the_pack_folder_then_the_name():
    """缺 `id` ⇒ 派生，次序 = **包名（那层文件夹）→ name**。

    🔴 这条用例**必须让两个源给出不同结果**，否则它是空用例：把包名与 name 都写成
    `dbs-xhs-title` 的话，两个源派生出的都是 `dbs_xhs_title` —— 连 `id_fallback`
    这一项整个删掉也照样绿（变异 N4 第一版就是这么漏过去的）。
    ⇒ 所以这里 **name 用中文（派生不出 id）、包名用 ASCII**。
    """
    # 第 1 段：包名能派生 ⇒ 用包名（哪怕 name 派生不出）
    s = uploaded.install(
        _zip([("dbs-xhs-title/SKILL.md", _md_min(name="小红书标题工具"))]))
    assert s.id == "dbs_xhs_title"
    assert s.version is None

    # 第 2 段：没有包裹（包名 = None）⇒ 回落到 name
    s2 = uploaded.install(_zip([("SKILL.md", _md_min(name="site-brief"))]))
    assert s2.id == "site_brief"

    # 第 3 段：两个源都派生不出（`75-titles` 不合 `^[a-z]`、汉字被 slug 丢掉）
    # ⇒ 必须**报错让人自己写**，⛔ 不是平台替用户发明一个 id
    with pytest.raises(uploaded.SkillInstallError, match="推不出来"):
        uploaded.install(_zip([("75-titles/SKILL.md", _md_min(name="小红书标题"))]))


def test_unversioned_packs_skip_the_same_version_gate():
    """🔴 `version` 缺失 ⇒ 那道「同一版本号的内容必须一字不变」的闸**对它不响**。

    ⚠️ 这条用例真正挡的是**反方向**：判据一旦写成裸的
    `installed_version == incoming_version`，两边都是 `None` 时为**真**
    ⇒ "两个都没写版本号"被判成"同一版" ⇒ **第二次上传（内容改过）反而被拒**，
    与设计意图完全相反（变异 N5 就是它）。
    """
    uploaded.install(_zip([("SKILL.md", _md_min(body="第一版"))]))
    s = uploaded.install(_zip([("SKILL.md", _md_min(body="改过的第二版"))]), overwrite=True)
    assert s.version is None


def test_unversioned_install_records_an_honest_attribution_key():
    """归因列（喂 `agent_turns.skill_versions`）必须**如实**说"未版本化"，
    ⛔ 不是把 `None` 拼进去（`None+ab12cd34`），也 ⛔ 不是编一个 `1.0.0`。"""
    s = uploaded.install(_zip([("SKILL.md", _md_min())]))
    key = uploaded.attributed_version(s)
    assert key.startswith("未版本化+")
    assert "None" not in key


def test_version_label_never_leaks_none():
    """🔴 名片那一行是**常驻系统提示词** ⇒ `v{None}` 印出来就是 `vNone`，每轮都在。"""
    from octoever.agent.skills.spec import version_label
    assert version_label(None) == "未版本化"
    assert version_label("1.0.0") == "v1.0.0"


def test_export_filename_of_an_unversioned_skill_says_unversioned(_jwt_secret):
    """🔴 导出文件名里**不许出现 `None`** —— 那等于把"没写版本号"说成"版本叫 None"。

    ⚠️ 这条**顺带**钉住第二件事：回落值必须是 **ASCII**。`Content-Disposition`
    是 latin-1 头 ⇒ 换成 `version_label()` 的「未版本化」会当场 500，
    而**只有真去导一个未版本化的包才会发现**（现有导出用例全带版本号）。
    """
    uploaded.install(_zip([("SKILL.md", _md_min())]))
    r = _export(_client(), "site_brief")
    assert r.status_code == 200, r.text
    disp = r.headers["content-disposition"]
    assert "None" not in disp
    assert "site_brief-unversioned.zip" in disp


# ══════════════════════════════════════════════════════════════
#  🆕 2026-10-05：容量上限（20MB / 48MB）· 「一次报全」
# ══════════════════════════════════════════════════════════════


def test_capacity_caps_are_the_agreed_numbers():
    """🔴 两个容量上限是 **2026-10-05 拍板**的数，不是随手值。

    ⚠️ 为什么值得单钉一条：其余容量用例全用常量**自己**构造越界
    （`MAX_UPLOAD_BYTES + 1`）⇒ 常量改成任何数它们**照样绿**。
    拍板依据（实测）写在 `zipguard.py` 那两个常量的注释里：
    社区流通的包是**整个仓库 zipball**，实测 7.18MB / 15.58MB。
    """
    assert zipguard.MAX_UPLOAD_BYTES == 20 * 1024 * 1024
    assert zipguard.MAX_TOTAL_UNCOMPRESSED == 48 * 1024 * 1024
    assert zipguard.MAX_TOTAL_UNCOMPRESSED / zipguard.MAX_UPLOAD_BYTES >= 2, \
        "解压倍数要留够（实测真包 2.4~2.9）—— 否则会出现「包收下了、解压却超」这种自相矛盾的拒绝"


def test_all_problems_are_reported_in_one_go_not_just_the_first():
    """🔴 **一次报全**：一个包同时有多种毛病 ⇒ **四类一次全列出来**。

    这条挡的是"首错即抛"那个形状，它在真实包上的表现是用户「改一个、传一次、
    再被拒下一个」—— 实测一个 377 条目的 zipball 里有 **245 个 `.ts`**，
    首错即抛就是 **245 轮**，而每轮报的还是同一类。

    ⚠️ 断言的是**四类都在**，⛔ 不是"报错里提到了某一类"：后者在首错即抛的实现下
    **照样绿**（第一类总会被报出来）⇒ 那是一条空用例。
    """
    with pytest.raises(zipguard.SkillPackError) as ei:
        zipguard.read_pack(_zip([
            ("SKILL.md", MD_OK),
            ("notes/a.ts", "x"),          # 后缀不在白名单
            ("notes/b.ts", "x"),          # 同类第 2 条：形态是"合并成一行 + 报条数"
            ("bad\\name.md", "x"),        # 名字含 `\`
            ("../escape.md", "x"),        # 路径穿越
            # ⚠️ 重名那两条必须**名字都合法**：上面那两条 `.ts` 连 `seen` 都进不去
            # （被后缀判据先拒了）⇒ 拿它们造重名**造不出来**，用例会静默少一类。
            ("references/ok.md", "x"),
            ("references/ok.md", "y"),
        ]))
    msg = str(ei.value)
    for kind in ("不在白名单", "含非法字符", "路径不合法", "重名"):
        assert kind in msg, f"这一类问题没被报出来：{kind}\n---\n{msg}"
    assert "共 5 处问题" in msg, f"条数不对（重名那条应算第 5 处）\n---\n{msg}"


def test_collecting_problems_did_not_turn_rejection_into_acceptance():
    """🔴 **反方向**：改成"收集"之后，只有一条问题的包**仍然必须被拒**。

    ⚠️ 这条不是废话 —— 把收尾那句 `_raise_problems` 漏掉（或写成"发现问题就
    跳过该条目、照常返回"），闸门就变成"报一堆错然后**把包收下**"。
    而按"返回的列表非空""有没有抛"写得松的用例**抓不到**它：
    `entries` 里那条好文件还在，返回值看起来一切正常。
    """
    with pytest.raises(zipguard.SkillPackError, match="不在白名单"):
        zipguard.read_pack(_zip([("SKILL.md", MD_OK), ("notes/a.ts", "x")]))


def test_total_cap_stops_reading_at_the_first_overrun(monkeypatch):
    """🔴 总量闸门一超 ⇒ **立刻停读**，后面的条目一个都不再碰。

    ⚠️ 可观测量是**收集到的条数**，⛔ 不是"同一句话刷几遍"：同一个 `head` 会被
    `_raise_problems` **合并成一行**，刷多少遍在文本上长得一模一样（我第一版就是这么
    写错的，变异 N10 当场证明那条断言是空的）。真正的差别在**头部那个总数**：
    不停读 ⇒ 后面每一条都再撞一次闸、每条都记一笔 ⇒ 条数变多。
    而它背后挡的是**内存**：不停读就是"闸门说了超了，却接着把整包读完"。

    ⚠️ 构造要对齐常量：`SKILL.md` 144 字节、每条 400 字节 ⇒ 前三条装得下（944），
    第 4 条超 ⇒ **只剩最后一条可越界**，停不停都差一条。
    """
    monkeypatch.setattr(zipguard, "MAX_TOTAL_UNCOMPRESSED", 1000)
    monkeypatch.setattr(zipguard, "MAX_ENTRY_BYTES", 10 ** 9)
    monkeypatch.setattr(zipguard, "MAX_UPLOAD_BYTES", 10 ** 9)
    monkeypatch.setattr(zipguard, "MAX_DECOMPRESSION_RATIO", 10 ** 9)
    monkeypatch.setattr(zipguard, "MAX_ENTRIES", 10 ** 9)
    items = [("SKILL.md", MD_OK)] + [(f"references/{i}.md", "y" * 400) for i in range(4)]
    with pytest.raises(zipguard.SkillPackError) as ei:
        zipguard.read_pack(_zip(items))
    msg = str(ei.value)
    assert "总量过大" in msg
    assert "共 1 处问题" in msg, \
        f"闸门超了之后还接着读后面的条目（那正是内存闸门要挡的事）\n---\n{msg}"
