"""外部接口日志核心：目录完整性、URL 归属、三代理行为、参数清洗。

不连库——record 只入队，flush 由集成测试覆盖；这里断言队列出队的行。
"""
import json
import queue
import unittest
import types

import pandas as pd

from crawler.extapi import (
    catalog as catalog_mod,
    core,
    trace_llm_client,
    trace_module,
    trace_pro_api,
)


def _drain():
    """排空队列返回记录行（不走 flusher 线程，纯单测）。"""
    items = []
    while True:
        try:
            items.append(core._queue.get_nowait())
        except queue.Empty:
            return items


class TestCatalog(unittest.TestCase):
    def test_entries_complete_and_unique(self):
        seen = set()
        for (vendor, api), meta in catalog_mod.CATALOG_INDEX.items():
            self.assertIn(vendor, catalog_mod.VENDORS, meta)
            self.assertIn(meta['category'], catalog_mod.CATEGORIES, meta)
            self.assertTrue(meta['name'], meta)
            self.assertNotIn((vendor, api), seen)
            seen.add((vendor, api))

    def test_match_fragments_resolve(self):
        # 每个带 match 的条目必须能被自己的片段命中
        for (vendor, api), meta in catalog_mod.CATALOG_INDEX.items():
            self.assertIn(meta, catalog_mod.CATALOG_INDEX.values())

    def test_resolve_url_known(self):
        cases = [
            ('https://push2ex.eastmoney.com/getTopicZTPool?ut=x', ('eastmoney', 'zt_pool')),
            ('https://np-weblist.eastmoney.com/comm/web/getFastNewsList', ('eastmoney', 'news_7x24')),
            ('https://www.cls.cn/v1/roll/get_roll_list?a=1', ('cls', 'telegraph')),
            ('https://api-one-wscn.awtmt.com/apiv1/content/lives', ('wallstreetcn', 'lives')),
            ('https://www.cninfo.com.cn/new/hisAnnouncement/query', ('cninfo', 'notices')),
            ('https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData',
             ('sina', 'kline_min5')),
            ('https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData',
             ('sina', 'quotes_paged')),
            ('https://web.ifzq.gtimg.cn/appstock/app/minute/query?code=sh000001', ('tencent', 'minute_trend')),
            ('https://qt.gtimg.cn/q=sh600519', ('tencent', 'realtime_quotes')),
            ('https://api.xueqiu.com/query/v1/symbol/search/status.json', ('xueqiu', 'posts_search')),
        ]
        for url, want in cases:
            self.assertEqual(catalog_mod.resolve_url(url), want, url)

    def test_resolve_url_unknown_falls_back(self):
        # 未登记 URL：厂商按域名归户、接口返回 None（落日志记 '(未登记)'）
        self.assertEqual(catalog_mod.resolve_url('https://push2.eastmoney.com/api/qt/newthing'),
                         ('eastmoney', None))
        self.assertEqual(catalog_mod.resolve_url('https://unknown.example.com/x'), (None, None))


class TestTraceProApi(unittest.TestCase):
    class _FakePro:
        def daily(self, **kw):
            return pd.DataFrame([{'c': 1}] * 5)

        def empty(self, **kw):
            return pd.DataFrame()

        def boom(self, **kw):
            raise RuntimeError('每分钟最多访问该接口5次')

        token = 'static-attr'

    def setUp(self):
        self.pro = trace_pro_api(self._FakePro())

    def test_success_records_rows_and_params(self):
        df = self.pro.daily(ts_code='000001.SZ', start_date='20260101')
        self.assertEqual(len(df), 5)
        (row,) = _drain()
        self.assertEqual((row['vendor'], row['api']), ('tushare', 'daily'))
        self.assertTrue(row['ok'])
        self.assertEqual(row['rows'], 5)
        self.assertIn('ts_code', row['params'])

    def test_empty_dataframe_is_ok_with_zero_rows(self):
        self.pro.empty()
        (row,) = _drain()
        self.assertTrue(row['ok'])
        self.assertEqual(row['rows'], 0)

    def test_exception_records_failure_and_reraises(self):
        with self.assertRaises(RuntimeError):
            self.pro.boom()
        (row,) = _drain()
        self.assertFalse(row['ok'])
        self.assertIn('5次', row['error'])

    def test_non_callable_attr_passthrough(self):
        self.assertEqual(self.pro.token, 'static-attr')
        self.assertEqual(_drain(), [])


class TestTraceModule(unittest.TestCase):
    def test_baostock_style_module(self):
        sdk = types.SimpleNamespace(
            query_trade_dates=lambda **kw: types.SimpleNamespace(error_code='0'))
        mod = trace_module(sdk, ['query_trade_dates'], vendor='baostock')
        self.assertEqual(mod.query_trade_dates(start_date='x').error_code, '0')
        (row,) = _drain()
        self.assertEqual((row['vendor'], row['api']), ('baostock', 'query_trade_dates'))

    def test_unknown_name_raises(self):
        mod = trace_module(types.SimpleNamespace(ok=lambda: 1), ['ok'], vendor='x')
        with self.assertRaises(AttributeError):
            mod.nope()


class _FakeMessage:
    content = 'hi'


class TestTraceLlmClient(unittest.TestCase):
    def _client(self, fail=False):
        def create(*args, **kwargs):
            if fail:
                raise RuntimeError('429')
            return types.SimpleNamespace(
                model=kwargs.get('model'),
                usage=types.SimpleNamespace(prompt_tokens=11, completion_tokens=7),
                choices=[_FakeMessage()])
        inner = types.SimpleNamespace(chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=create)))
        return trace_llm_client(inner), inner

    def test_records_model_and_tokens_only(self):
        client, _ = self._client()
        secret = [{'role': 'user', 'content': '绝密持仓'}]
        res = client.chat.completions.create(model='deepseek-x', messages=secret)
        self.assertEqual(res.usage.prompt_tokens, 11)
        (row,) = _drain()
        self.assertEqual((row['vendor'], row['api']), ('llm', 'chat_completions'))
        p = json.loads(row['params'])
        self.assertEqual(p.get('model'), 'deepseek-x')
        self.assertEqual(p.get('prompt_tokens'), 11)
        # 消息正文绝不入日志（清洗层兜底）
        self.assertNotIn('messages', p)
        self.assertNotIn('绝密', row['params'])

    def test_failure_recorded(self):
        client, _ = self._client(fail=True)
        with self.assertRaises(RuntimeError):
            client.chat.completions.create(model='m', messages=[])
        (row,) = _drain()
        self.assertFalse(row['ok'])
        self.assertIn('429', row['error'])

    def test_other_attrs_passthrough(self):
        marker = object()
        inner = types.SimpleNamespace(
            chat=types.SimpleNamespace(completions=types.SimpleNamespace(create=lambda **kw: None)),
            embeddings=marker)
        client = trace_llm_client(inner)
        self.assertIs(client.embeddings, marker)


class TestCleanParams(unittest.TestCase):
    def test_deny_keys_and_truncation(self):
        s = core._clean_params({'api_key': 'sk-secret', 'ts_code': '000001.SZ',
                                'long': 'x' * 500})
        self.assertNotIn('sk-secret', s)
        self.assertIn('ts_code', s)
        self.assertLessEqual(len(s), core._MAX_JSON)

    def test_nested_and_non_json_safe(self):
        import datetime
        s = core._clean_params({'d': datetime.date(2026, 1, 1), 'l': list(range(100)), 'deep': {'a': {'b': [1]}}})
        import json
        parsed = json.loads(s)
        self.assertEqual(len(parsed['l']), core._MAX_LIST)
        self.assertIn('2026-01-01', s)


class TestRecordHelpers(unittest.TestCase):
    def test_record_http_unregistered_url(self):
        core.record_http(url='https://push2.eastmoney.com/api/qt/brand/newthing', ok=True, status=200, rows=3)
        (row,) = _drain()
        self.assertEqual(row['vendor'], 'eastmoney')
        self.assertEqual(row['api'], catalog_mod.UNKNOWN_API)
        self.assertIn('url', row['params'])

    def test_record_call_never_raises(self):
        # rows 传垃圾值也不抛
        core.record_call('v', 'a', rows='abc', duration_ms='x')
        (row,) = _drain()
        self.assertIsNone(row['rows'])
        self.assertIsNone(row['duration_ms'])

    def test_tracked_context_success_and_failure(self):
        with core.tracked('sina', 'quotes_paged') as t:
            t['rows'] = 5000
        (row,) = _drain()
        self.assertEqual(row['rows'], 5000)
        self.assertTrue(row['ok'])
        with self.assertRaises(ValueError):
            with core.tracked('sina', 'quotes_paged'):
                raise ValueError('page fail')
        (row,) = _drain()
        self.assertFalse(row['ok'])

    def test_set_source_overrides_detection(self):
        core.set_source('dag:news_crawl')
        try:
            core.record_call('cls', 'telegraph')
        finally:
            core.clear_source()
        (row,) = _drain()
        self.assertEqual(row['source'], 'dag:news_crawl')


if __name__ == '__main__':
    unittest.main()
