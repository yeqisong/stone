"""实时分析扩展模块纯逻辑单测：晋级率、周期档位启发式、昨涨停溢价聚合。"""
from app.rt_modules import auction_rows, cycle_level, promo_rate


class TestPromoRate:
    def test_basic(self):
        assert promo_rate(["a", "b", "c"], ["a", "b", "x"]) == round(2 / 3, 4)

    def test_empty_prev_is_none(self):
        assert promo_rate([], ["a"]) is None
        assert promo_rate(["a"], []) == 0.0

    def test_dedup(self):
        assert promo_rate(["a", "a"], ["a"]) == 1.0


class TestCycleLevel:
    def _m(self, **over):
        m = {"height": 4, "height_prev": 4, "promo": 0.5, "premium": 2.5,
             "broken_rate": 0.25, "limit_up": 60, "limit_down": 3, "broken": 20}
        m.update(over)
        return m

    def test_climax(self):
        # 高潮 = 高位（≥5 板）且高度不再抬升、赚钱效应仍强
        r = cycle_level(self._m(height=5, height_prev=5, promo=0.6, premium=4.0))
        assert r["level"] == "climax"

    def test_height_rising_at_5_is_fervor_not_climax(self):
        r = cycle_level(self._m(height=5, height_prev=4, promo=0.6, premium=4.0))
        assert r["level"] == "fervor"

    def test_ebb_height_down_and_promo_weak(self):
        r = cycle_level(self._m(height=3, height_prev=5, promo=0.25, premium=0.5))
        assert r["level"] == "ebb"
        assert any("回落" in x for x in r["reasons"])

    def test_ebb_via_premium_only(self):
        r = cycle_level(self._m(height=4, height_prev=5, promo=0.6, premium=0.2))
        assert r["level"] == "ebb"

    def test_diverge(self):
        r = cycle_level(self._m(height=4, height_prev=5, promo=0.5, premium=2.0, broken_rate=0.40))
        assert r["level"] == "diverge"

    def test_fervor(self):
        r = cycle_level(self._m(height=5, height_prev=4, promo=0.55, premium=3.0))
        assert r["level"] == "fervor"

    def test_start_low_height(self):
        r = cycle_level(self._m(height=3, height_prev=2, promo=0.55, premium=2.5))
        assert r["level"] == "start"

    def test_neutral_fallback(self):
        r = cycle_level(self._m(height=2, height_prev=3, promo=0.40, premium=1.5, broken_rate=0.20))
        assert r["level"] == "neutral"

    def test_no_data(self):
        r = cycle_level({"height": None})
        assert r["level"] == "neutral"
        assert "数据不足" in r["reasons"][0]

    def test_missing_promo_premium_still_classifies(self):
        # 晋级率/溢价缺失时不一票否决：按剩余指标判（高潮要求两者任一缺失即不判高潮）
        r = cycle_level(self._m(height=5, promo=None, premium=None))
        assert r["level"] != "climax"


class TestAuctionRows:
    def _q(self, prev_close, open_=None, price=None, amount=1e8, name="x"):
        return {"code": "000001", "name": name, "prev_close": prev_close,
                "open": open_, "price": price, "amount": amount}

    def test_premiums_and_sort(self):
        pool = [{"code": "a", "name": "A", "lbc": 2}, {"code": "b", "name": "B", "lbc": 1}]
        quotes = {
            "a": {**self._q(10.0, open_=10.5, price=11.0), "code": "a"},
            "b": {**self._q(20.0, open_=19.0, price=19.5), "code": "b"},
        }
        out = auction_rows(pool, quotes)
        assert out["rows"][0]["code"] == "a"
        assert out["rows"][0]["premium"] == 10.0
        assert out["rows"][0]["open_premium"] == 5.0
        s = out["summary"]
        assert s["quoted"] == 2
        assert s["avg_premium"] == round((10.0 + (-2.5)) / 2, 2)
        assert s["strong"] == 1 and s["weak"] == 1

    def test_w2s_s2w_flags(self):
        pool = [{"code": "a", "name": "A", "lbc": 1}, {"code": "b", "name": "B", "lbc": 1}]
        quotes = {
            "a": {**self._q(10.0, open_=9.9, price=10.4), "code": "a"},   # 弱转强
            "b": {**self._q(10.0, open_=10.6, price=10.05), "code": "b"},  # 强转弱
        }
        out = auction_rows(pool, quotes)
        flags = {r["code"]: r["flag"] for r in out["rows"]}
        assert flags["a"] == "弱转强"
        assert flags["b"] == "强转弱"
        assert out["summary"]["w2s"] == 1 and out["summary"]["s2w"] == 1

    def test_pre_auction_open_zero(self):
        # 09:25 前 open=0 → 竞价溢价 None 而不是 +∞
        out = auction_rows([{"code": "a", "name": "A", "lbc": 1}],
                           {"a": {**self._q(10.0, open_=0, price=10.2), "code": "a"}})
        assert out["rows"][0]["open_premium"] is None

    def test_missing_quote_row(self):
        out = auction_rows([{"code": "zz", "name": "Z", "lbc": 1}], {})
        assert out["rows"][0]["missing"] is True
        assert out["rows"][0]["premium"] is None
