"""实时分析扩展模块权限测试（design/14 §12）：独立节点可分开授权 + 双角色验证。

关键点：/api/market/rtmod/* 必须命中自己的规则（排在 /api/market/.* 前缀兜底之前），
否则被 research.market.view 截胡、「分开授权」就名存实亡。
"""
import unittest

from app.auth.definitions import (
    PERSONAL_PERMISSION_CODES,
    PERMISSION_CODES,
    PERMISSION_NODES,
    ROLE_PERMISSIONS,
)
from app.auth.route_permissions import resolve_rule
from app.auth.service import Grant, Principal

CYCLE = "research.rtmod.cycle"
AUCTION = "research.rtmod.auction"
CONTAINER = "research.realtime.view"
SYSTEM_ROLES = ("admin", "operator", "trader", "analyst", "viewer")


def _principal(*codes):
    return Principal(user_id=7, username="u7",
                     permissions={c: Grant(c, "global", False) for c in codes})


class TestRtmodRoutes(unittest.TestCase):
    def test_routes_own_their_codes(self):
        # 必须命中独立节点，而不是 /api/market/.* 兜底（前缀兜底=分开授权失效）
        for path, code in (("/api/market/rtmod/cycle", CYCLE),
                           ("/api/market/rtmod/auction", AUCTION)):
            rule = resolve_rule("GET", path)
            self.assertIsNotNone(rule, path)
            self.assertEqual(rule.permission, code, path)

    def test_market_view_does_not_grant_rtmod(self):
        p = _principal("research.market.view")
        rule_c = resolve_rule("GET", "/api/market/rtmod/cycle")
        self.assertFalse(p.can(rule_c.permission))


class TestRtmodNodes(unittest.TestCase):
    def test_nodes_registered(self):
        for code in (CYCLE, AUCTION):
            node = next((n for n in PERMISSION_NODES if n["code"] == code), None)
            self.assertIsNotNone(node, code)
            self.assertEqual(node["parent"], CONTAINER, code)
            self.assertEqual(node["type"], "data", code)
            self.assertIn(code, PERMISSION_CODES)
            # 全局共享数据：不进 personal，也不是 public
            self.assertNotIn(code, PERSONAL_PERMISSION_CODES, code)

    def test_container_note_lists_modules(self):
        note = next(n for n in PERMISSION_NODES if n["code"] == CONTAINER).get("note", "")
        self.assertIn(CYCLE, note)
        self.assertIn(AUCTION, note)


class TestRtmodRoleMatrix(unittest.TestCase):
    def test_system_roles_granted(self):
        for role in SYSTEM_ROLES:
            grants = {(c, s, so) for c, s, so in ROLE_PERMISSIONS[role]}
            for code in (CYCLE, AUCTION):
                self.assertIn((code, "global", False), grants, (role, code))

    def test_support_not_granted(self):
        codes = {c for c, _s, _so in ROLE_PERMISSIONS["support"]}
        self.assertFalse({CYCLE, AUCTION} & codes)


class TestRtmodDoubleRole(unittest.TestCase):
    """有权通过 + 无权拒绝：授权了周期不等于授权了竞价。"""

    def test_cycle_only_grant(self):
        p = _principal(CONTAINER, CYCLE)
        self.assertTrue(p.can(CYCLE))
        self.assertFalse(p.can(AUCTION))

    def test_auction_only_grant(self):
        p = _principal(CONTAINER, AUCTION)
        self.assertTrue(p.can(AUCTION))
        self.assertFalse(p.can(CYCLE))

    def test_both_grant(self):
        p = _principal(CONTAINER, CYCLE, AUCTION)
        self.assertTrue(p.can(CYCLE))
        self.assertTrue(p.can(AUCTION))


if __name__ == "__main__":
    unittest.main()
