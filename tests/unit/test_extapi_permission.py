"""外部接口监控节点的权限矩阵：有权通过 + 无权 403/隐藏。

`system.extapi.view`（admin，tab `ea` /ext-api）：接口目录与调用日志都是
运维监控面，仅 admin 默认授予；operator/trader/analyst/viewer/support 不授。
"""
import unittest

from app.auth.definitions import (
    PERSONAL_PERMISSION_CODES,
    PERMISSION_CODES,
    PERMISSION_NODES,
    ROLE_PERMISSIONS,
)
from app.auth.route_permissions import ROUTE_RULES, resolve_rule
from app.auth.service import Grant, Principal

NODE = "system.extapi.view"
ROUTES = (
    ("GET", "/api/ext_api/catalog", NODE),
    ("GET", "/api/ext_api/logs", NODE),
    ("GET", "/api/ext_api/logs?vendor=tushare&page=2", NODE),
)
SYSTEM_ROLES = ("admin", "operator", "trader", "analyst", "viewer")


def _principal(*codes, support_only=False):
    return Principal(user_id=7, username="u7",
                     permissions={c: Grant(c, "global", support_only) for c in codes})


class TestExtApiNode(unittest.TestCase):
    def test_node_declared_admin_backend_tab(self):
        node = next(n for n in PERMISSION_NODES if n["code"] == NODE)
        self.assertEqual(node["type"], "admin")
        self.assertIsNone(node["parent"])
        self.assertEqual(node["route"], "ea")
        # 运维监控面：非个人数据、非公共节点
        self.assertNotIn(NODE, PERSONAL_PERMISSION_CODES)
        self.assertFalse(NODE.startswith("public."))

    def test_routes_map_to_node(self):
        for method, path, perm in ROUTES:
            rule = resolve_rule(method, path)
            self.assertIsNotNone(rule, path)
            self.assertEqual(rule.permission, perm, path)

    def test_node_in_codes(self):
        self.assertIn(NODE, PERMISSION_CODES)

    def test_no_route_uses_node_as_auth_only(self):
        # 每条规则都必须显式带权限码（本节点只有 GET 两条），防止误挂到 auth_only
        for rule in ROUTE_RULES:
            if rule.permission == NODE:
                self.assertFalse(rule.auth_only, rule.pattern)
                self.assertFalse(rule.public, rule.pattern)


class TestExtApiRoleMatrix(unittest.TestCase):
    def test_only_admin_granted_by_default(self):
        for role in SYSTEM_ROLES:
            if role == "admin":
                self.assertIn((NODE, "global", False), set(ROLE_PERMISSIONS[role]), role)
            else:
                self.assertNotIn(NODE, {c for c, _s, _so in ROLE_PERMISSIONS[role]}, role)
        # support 只借支持会话看个人数据，运维监控面不借
        self.assertNotIn(NODE, {c for c, _s, _so in ROLE_PERMISSIONS["support"]})

    def test_no_support_only_grant(self):
        for role, grants in ROLE_PERMISSIONS.items():
            for code, _scope, support_only in grants:
                if code == NODE:
                    self.assertFalse(support_only, role)


class TestExtApiDoubleRole(unittest.TestCase):
    """有权通过 + 无权 403/隐藏。"""

    def test_admin_grant_passes(self):
        p = _principal(NODE)
        self.assertTrue(p.can(NODE))
        for method, path, _perm in ROUTES:
            rule = resolve_rule(method, path)
            self.assertTrue(p.can(rule.permission), path)

    def test_operator_style_missing_grant_hidden_and_403(self):
        # operator（未授新码的老角色/默认矩阵）：入口 tab 隐藏、接口 403
        p = _principal("system.status.view", "dag.view")
        self.assertFalse(p.can(NODE))
        for method, path, _perm in ROUTES:
            rule = resolve_rule(method, path)
            self.assertFalse(p.can(rule.permission), path)

    def test_support_mode_missing_grant(self):
        p = _principal("portfolio.position.view", support_only=True)
        self.assertFalse(p.can(NODE))


if __name__ == "__main__":
    unittest.main()
