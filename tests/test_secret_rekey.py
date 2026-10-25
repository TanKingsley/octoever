"""平台配置密钥盘点 / 换钥（V4c）。

判据咬住四件会让换钥**静默写坏库**的事：

1. **盘点只给 key id，不给明文**（输出/备份都可能被贴进工单）。
2. **换钥后新钥能解、旧钥解不开**；重复跑是幂等的（换一半崩掉能原样重跑）。
3. **明文行 / 第三把钥匙加密的行 ⇒ 一行都不写**（半换的库最难查）。
4. **备份里只有密文**。
"""

from __future__ import annotations

import json

import pytest

from octoever.utils import secret_box
from octoever.utils import secret_rekey as rk
from octoever.utils.settings_store import delete_override, get_override, set_override

OLD = "old-platform-key-0123456789"
NEW = "new-platform-key-0123456789"
THIRD = "third-platform-key-0123456789"

#: 只动这两个字段（`names=` 把范围钉住），⛔ 不碰用户库里其它 secret 行。
NAMES = ["sso_client_secret", "openai_api_key"]


@pytest.fixture(autouse=True)
def _clean_rows():
    snap = {n: get_override(n) for n in NAMES}
    for n in NAMES:
        delete_override(n)
    yield
    for n in NAMES:
        delete_override(n)
        if snap[n] is not None:
            set_override(n, snap[n])


def _states() -> dict[str, rk.RowState]:
    return {s.name: s for s in rk.load_states(NAMES)}


def test_盘点只给状态与keyid不给明文():
    set_override("sso_client_secret", secret_box.encrypt_with("hunter2-value", OLD))
    set_override("openai_api_key", "sk-plaintext-should-be-flagged")

    st = _states()
    assert st["sso_client_secret"].state == "encrypted"
    assert st["sso_client_secret"].key_id == secret_box.key_id_for(OLD)
    assert st["openai_api_key"].state == "plaintext"

    shown = repr([s for s in st.values()])
    assert "hunter2-value" not in shown
    assert "sk-plaintext-should-be-flagged" not in shown


def test_换钥后新钥可解旧钥不可且幂等(tmp_path):
    set_override("sso_client_secret", secret_box.encrypt_with("secret-A", OLD))
    set_override("openai_api_key", secret_box.encrypt_with("secret-B", OLD))

    report = rk.rekey(OLD, NEW, apply=True, backup_dir=tmp_path, names=NAMES)
    assert report.rekeyed == sorted(NAMES)
    assert report.pending == sorted(NAMES)

    stored = {n: get_override(n) for n in NAMES}
    assert secret_box.decrypt_with(stored["sso_client_secret"], NEW) == "secret-A"
    assert secret_box.decrypt_with(stored["openai_api_key"], NEW) == "secret-B"
    with pytest.raises(secret_box.KeyMismatch):
        secret_box.decrypt_with(stored["sso_client_secret"], OLD)

    # 幂等：再跑一次，全部落在 already，库不变
    again = rk.rekey(OLD, NEW, apply=True, backup_dir=False, names=NAMES)
    assert again.rekeyed == []
    assert again.already == sorted(NAMES)
    assert {n: get_override(n) for n in NAMES} == stored


def test_备份只有密文(tmp_path):
    set_override("sso_client_secret", secret_box.encrypt_with("very-secret", OLD))
    report = rk.rekey(OLD, NEW, apply=True, backup_dir=tmp_path, names=NAMES)

    from pathlib import Path
    path = Path(report.backup)
    text = path.read_text(encoding="utf-8")
    payload = json.loads(text)
    assert payload["rows"]["sso_client_secret"].startswith("enc:")
    assert "very-secret" not in text
    assert (path.stat().st_mode & 0o777) == 0o600


def test_明文行阻断且一行都不写():
    enc = secret_box.encrypt_with("keep-me", OLD)
    set_override("sso_client_secret", enc)
    set_override("openai_api_key", "plaintext-row")

    with pytest.raises(rk.RekeyError, match="无法重加密"):
        rk.rekey(OLD, NEW, apply=True, backup_dir=False, names=NAMES)
    assert get_override("sso_client_secret") == enc, "被阻断时不该改动任何行"


def test_第三把钥匙阻断且一行都不写():
    old_enc = secret_box.encrypt_with("keep-me", OLD)
    other = secret_box.encrypt_with("unknown", THIRD)
    set_override("sso_client_secret", old_enc)
    set_override("openai_api_key", other)

    with pytest.raises(rk.RekeyError, match="无法重加密"):
        rk.rekey(OLD, NEW, apply=True, backup_dir=False, names=NAMES)
    assert get_override("sso_client_secret") == old_enc
    assert get_override("openai_api_key") == other


def test_新旧根钥相同直接拒():
    with pytest.raises(rk.RekeyError, match="相同"):
        rk.rekey(OLD, OLD, apply=False, names=NAMES)


def test_dry_run不改库():
    enc = secret_box.encrypt_with("keep-me", OLD)
    set_override("sso_client_secret", enc)

    report = rk.rekey(OLD, NEW, apply=False, names=NAMES)
    assert report.pending == ["sso_client_secret"]
    assert get_override("sso_client_secret") == enc
