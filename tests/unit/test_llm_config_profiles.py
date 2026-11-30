"""LLM 运行时配置多档位（多配置 + 切换启用）单元测试。

覆盖：旧平铺结构读时迁移（存量配置自动成为第一档位）、get_llm_settings 按启用
档位解析、档位 CRUD/激活/删除边界、key 掩码不出接口。
"""
import json
import unittest
from unittest.mock import patch

from fastapi import HTTPException

from app.config import Settings
from app.llm_runtime import (
    DEFAULT_PROFILE_ID,
    get_llm_settings,
    normalize_profiles,
    read_profiles,
)


class FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def fetchone(self):
        return self._rows[0] if self._rows else None


class FakeDB:
    """只识别 strategy_config 的 SELECT / INSERT..ON CONFLICT（llm_config 读写路径）。"""

    def __init__(self, params=None):
        self.params = params      # dict 或 None（无行）
        self.written = None
        self.committed = 0

    def execute(self, sql, bind=None):
        s = str(sql)
        if "FROM strategy_config" in s:
            if self.params is None:
                return FakeResult([])
            return FakeResult([(json.dumps(self.params, ensure_ascii=False),)])
        if "INSERT INTO strategy_config" in s:
            self.params = json.loads(bind["p"])
            self.written = self.params
            return FakeResult([])
        raise AssertionError(f"FakeDB 未识别的 SQL: {s[:120]}")

    def commit(self):
        self.committed += 1

    def rollback(self):
        pass

    def close(self):
        pass


ENV_LLM = {"api_key": "env-key-9999", "base_url": "https://env.example.com", "model": "env-model"}


def patched_env():
    return patch.object(Settings, "llm_config",
                        property(lambda self: dict(ENV_LLM)))


FLAT_ROW = {
    "api_key": "sk-old-key-abcd",
    "base_url": "https://opencode.ai/inference/go/openai/v1",
    "model": "deepseek-v4.1-flash",
    "rpm": 2,
    "workers": 1,
}


class TestNormalizeProfiles(unittest.TestCase):
    def test_old_flat_format_migrates_to_first_profile(self):
        """旧平铺结构 → 自动包成第一档位（id=default），字段不丢，active 指向它。"""
        out = normalize_profiles(dict(FLAT_ROW))
        self.assertEqual(len(out["profiles"]), 1)
        p = out["profiles"][0]
        self.assertEqual(p["id"], DEFAULT_PROFILE_ID)
        self.assertEqual(p["api_key"], FLAT_ROW["api_key"])
        self.assertEqual(p["base_url"], FLAT_ROW["base_url"])
        self.assertEqual(p["model"], FLAT_ROW["model"])
        self.assertEqual(p["rpm"], 2)
        self.assertEqual(p["workers"], 1)
        self.assertTrue(p["name"])
        self.assertEqual(out["active_id"], DEFAULT_PROFILE_ID)

    def test_new_format_passthrough_and_idempotent(self):
        raw = {"active_id": "p2", "profiles": [
            {"id": "p1", "name": "A", "api_key": "k1"},
            {"id": "p2", "name": "B", "api_key": "k2"},
        ]}
        once = normalize_profiles(raw)
        self.assertEqual(once["active_id"], "p2")
        self.assertEqual([p["id"] for p in once["profiles"]], ["p1", "p2"])
        self.assertEqual(normalize_profiles(once), once)

    def test_empty_and_dangling_active(self):
        empty = normalize_profiles({})
        self.assertEqual(empty, {"active_id": "", "profiles": []})
        dangling = normalize_profiles({"active_id": "nope", "profiles": [{"id": "p1"}]})
        self.assertEqual(dangling["active_id"], "p1", "悬空 active 应回落第一档位")

    def test_missing_ids_filled(self):
        out = normalize_profiles({"profiles": [{"api_key": "k"}, {"api_key": "m"}]})
        self.assertEqual([p["id"] for p in out["profiles"]], [DEFAULT_PROFILE_ID, "p2"])


class TestReadAndResolve(unittest.TestCase):
    def test_read_profiles_migrates_flat_row(self):
        db = FakeDB(params=dict(FLAT_ROW))
        out = read_profiles(db)
        self.assertEqual(out["active_id"], DEFAULT_PROFILE_ID)
        self.assertEqual(out["profiles"][0]["api_key"], FLAT_ROW["api_key"])

    def test_read_profiles_no_row(self):
        self.assertEqual(read_profiles(FakeDB(params=None)),
                         {"active_id": "", "profiles": []})

    def test_get_llm_settings_resolves_active_profile(self):
        raw = {"active_id": "p2", "profiles": [
            {"id": "p1", "name": "A", "api_key": "k1", "base_url": "https://a", "model": "m1",
             "rpm": 3, "workers": 2},
            {"id": "p2", "name": "B", "api_key": "k2", "base_url": "https://b", "model": "m2",
             "rpm": 5, "workers": 4},
        ]}
        with patched_env():
            llm = get_llm_settings(FakeDB(params=raw))
        self.assertEqual(llm["api_key"], "k2", "应解析启用中档位")
        self.assertEqual(llm["base_url"], "https://b")
        self.assertEqual(llm["model"], "m2")
        self.assertEqual(llm["rpm"], 5)
        self.assertEqual(llm["workers"], 4)
        self.assertEqual(llm["models"], ["m2"], "未配 models 清单时至少含默认模型")

    def test_get_llm_settings_env_fallback_per_field(self):
        """启用档位缺字段时逐字段回落 env；rpm/workers 回落保守缺省。"""
        raw = {"active_id": "p1", "profiles": [{"id": "p1", "api_key": "db-key"}]}
        with patched_env():
            llm = get_llm_settings(FakeDB(params=raw))
        self.assertEqual(llm["api_key"], "db-key", "档位值优先于 env")
        self.assertEqual(llm["base_url"], ENV_LLM["base_url"])
        self.assertEqual(llm["model"], ENV_LLM["model"])
        self.assertGreaterEqual(llm["rpm"], 1)
        self.assertGreaterEqual(llm["workers"], 1)

    def test_get_llm_settings_models_string_parsed(self):
        raw = {"active_id": "p1", "profiles": [
            {"id": "p1", "model": "m1", "models": "m1, m2\nm3"}]}
        with patched_env():
            llm = get_llm_settings(FakeDB(params=raw))
        self.assertEqual(llm["models"], ["m1", "m2", "m3"])


class TestLLMConfigAPI(unittest.TestCase):
    def _api(self):
        from app.api import settings as S
        return S

    def setUp(self):
        self.S = self._api()
        self.db = FakeDB(params=dict(FLAT_ROW))
        self._patcher = patch.object(self.S, "get_sync_db", lambda: self.db)
        self._patcher.start()

    def tearDown(self):
        self._patcher.stop()

    def test_get_masks_key_and_lists_profiles(self):
        out = self.S.get_llm_config(user="tester")
        self.assertEqual(len(out["profiles"]), 1)
        p = out["profiles"][0]
        self.assertNotIn("api_key", p, "明文 key 不得出接口")
        self.assertEqual(p["key_tail"], "abcd")
        self.assertTrue(p["configured"])
        # 顶层兼容快照 = 启用中档位
        self.assertEqual(out["active_id"], DEFAULT_PROFILE_ID)
        self.assertEqual(out["model"], FLAT_ROW["model"])
        self.assertEqual(out["key_tail"], "abcd")

    def test_save_new_profile_with_activate(self):
        body = self.S.LLMConfig(name="第二套", api_key="sk-new-8888", base_url="https://b.example.com",
                                model="glm-5.3-flash", rpm=10, workers=3, activate=True)
        out = self.S.save_llm_config(body, user="tester")
        new_id = out["id"]
        self.assertNotEqual(new_id, DEFAULT_PROFILE_ID)
        saved = self.db.written
        self.assertEqual(saved["active_id"], new_id, "activate=True 应切换启用")
        self.assertEqual(len(saved["profiles"]), 2)
        self.assertEqual(saved["profiles"][1]["api_key"], "sk-new-8888")
        # 原第一档位不受影响
        self.assertEqual(saved["profiles"][0]["api_key"], FLAT_ROW["api_key"])

    def test_save_existing_keeps_key_when_blank(self):
        body = self.S.LLMConfig(id=DEFAULT_PROFILE_ID, name="改名", model="new-model")
        out = self.S.save_llm_config(body, user="tester")
        saved = self.db.written
        self.assertEqual(saved["active_id"], DEFAULT_PROFILE_ID, "未点激活不换启用档位")
        p = saved["profiles"][0]
        self.assertEqual(p["api_key"], FLAT_ROW["api_key"], "api_key 留空=保留已存值")
        self.assertEqual(p["name"], "改名")
        self.assertEqual(p["model"], "new-model")
        self.assertEqual(p["rpm"], 2, "rpm=0 保留已存值")
        self.assertEqual(out["key_tail"], "abcd")

    def test_save_unknown_profile_404(self):
        with self.assertRaises(HTTPException) as ctx:
            self.S.save_llm_config(self.S.LLMConfig(id="ghost"), user="tester")
        self.assertEqual(ctx.exception.status_code, 404)

    def test_activate_switches_active(self):
        self.db.params = {"active_id": "p1", "profiles": [
            {"id": "p1", "name": "A", "api_key": "k1"},
            {"id": "p2", "name": "B", "api_key": "k2"}]}
        out = self.S.activate_llm_config(self.S.LLMProfileRef(id="p2"), user="tester")
        self.assertEqual(out["active_id"], "p2")
        self.assertEqual(self.db.written["active_id"], "p2")
        self.assertGreater(self.db.committed, 0)

    def test_activate_unknown_404(self):
        with self.assertRaises(HTTPException) as ctx:
            self.S.activate_llm_config(self.S.LLMProfileRef(id="ghost"), user="tester")
        self.assertEqual(ctx.exception.status_code, 404)

    def test_delete_refuses_last_profile(self):
        with self.assertRaises(HTTPException) as ctx:
            self.S.delete_llm_config(self.S.LLMProfileRef(id=DEFAULT_PROFILE_ID), user="tester")
        self.assertEqual(ctx.exception.status_code, 422, "最后一套配置不可删")

    def test_delete_active_falls_back_to_first_remaining(self):
        self.db.params = {"active_id": "p2", "profiles": [
            {"id": "p1", "name": "A", "api_key": "k1"},
            {"id": "p2", "name": "B", "api_key": "k2"}]}
        out = self.S.delete_llm_config(self.S.LLMProfileRef(id="p2"), user="tester")
        self.assertEqual(out["active_id"], "p1", "删启用中档位回落第一个剩余")
        self.assertEqual([p["id"] for p in self.db.written["profiles"]], ["p1"])

    def test_delete_non_active_keeps_active(self):
        self.db.params = {"active_id": "p1", "profiles": [
            {"id": "p1", "name": "A", "api_key": "k1"},
            {"id": "p2", "name": "B", "api_key": "k2"}]}
        out = self.S.delete_llm_config(self.S.LLMProfileRef(id="p2"), user="tester")
        self.assertEqual(out["active_id"], "p1")

    def test_delete_unknown_404(self):
        with self.assertRaises(HTTPException) as ctx:
            self.S.delete_llm_config(self.S.LLMProfileRef(id="ghost"), user="tester")
        self.assertEqual(ctx.exception.status_code, 404)

    def test_test_endpoint_without_key_reports_error(self):
        """档位与 env 都无 key 时给明确文案，不抛异常。"""
        self.db.params = {"active_id": "p1", "profiles": [{"id": "p1", "name": "空", "model": "m"}]}
        with patch.object(Settings, "llm_config",
                          property(lambda self: {"api_key": "", "base_url": "", "model": ""})):
            out = self.S.test_llm_config(self.S.LLMConfig(id="p1"), user="tester")
        self.assertFalse(out["ok"])
        self.assertEqual(out["error"], "未配置 API Key")

    def test_test_endpoint_404_gets_base_url_hint(self):
        """404（base_url 路径错，如误填 /anthropic）应在错误文案里附修正提示。"""
        self.db.params = {"active_id": "p1", "profiles": [
            {"id": "p1", "name": "错路径", "api_key": "k", "base_url": "https://x/anthropic",
             "model": "m"}]}

        class _NotFound(Exception):
            pass

        import app.llm_runtime as rt
        fake_client = type("C", (), {})()
        fake_client.chat = type("Ch", (), {})()
        fake_client.chat.completions = type("Cc", (), {})()
        fake_client.chat.completions.create = lambda **kw: (_ for _ in ()).throw(
            _NotFound("Error code: 404 - {'error': {'message': 'Not Found', 'type': 'not_found_error'}}"))
        with patch.object(rt, "build_client", lambda *a, **kw: fake_client):
            out = self.S.test_llm_config(self.S.LLMConfig(id="p1"), user="tester")
        self.assertFalse(out["ok"])
        self.assertIn("404", out["error"])
        self.assertIn("OpenAI 兼容端点", out["error"], "404 应附 base_url 修正提示")


if __name__ == "__main__":
    unittest.main()
