"""权限模块测试 —— 角色级别 + 权限校验。"""

import pytest

from octoever.utils.permissions import (
    PERMISSIONS, ROLES, get_role_level, get_user_info,
)


class TestRoles:
    def test_admin_level(self):
        assert get_role_level("admin") == 100

    def test_analyst_level(self):
        assert get_role_level("analyst") == 60

    def test_editor_level(self):
        assert get_role_level("editor") == 40

    def test_viewer_level(self):
        assert get_role_level("viewer") == 20

    def test_unknown_role(self):
        assert get_role_level("nonexistent") == 0

    def test_empty_role(self):
        assert get_role_level("") == 0


class TestPermissionLevels:
    def test_viewer_can_query(self):
        assert get_role_level("viewer") >= PERMISSIONS["query"]

    def test_viewer_cannot_edit_semantic(self):
        assert get_role_level("viewer") < PERMISSIONS["semantic"]

    def test_editor_can_create_board(self):
        assert get_role_level("editor") >= PERMISSIONS["board_create"]

    def test_editor_cannot_manage_users(self):
        assert get_role_level("editor") < PERMISSIONS["user_manage"]

    def test_admin_can_do_everything(self):
        for perm, level in PERMISSIONS.items():
            assert get_role_level("admin") >= level, f"Admin should have {perm}({level})"


class TestRoleHierarchy:
    def test_hierarchy_order(self):
        levels = [ROLES[r]["level"] for r in ["admin", "analyst", "editor", "viewer"]]
        assert levels == sorted(levels, reverse=True)

    def test_all_roles_have_name(self):
        for role, info in ROLES.items():
            assert "name" in info
            assert "level" in info
