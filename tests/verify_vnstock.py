import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import create_app
from core.database import DatabaseManager
from core.parquet_store import ParquetCandleStore
from modules.vnstock.backtester import VnRuleCondition, VnStockBacktester
from modules.vnstock.indicators import compute_vnstock_indicator


class TestVnStockModule(unittest.TestCase):
    def _make_sample_df(self, n: int = 120, base_price: float = 50000.0) -> pd.DataFrame:
        dates = pd.bdate_range("2024-01-02", periods=n)
        prices = [base_price + i * 250.0 + (400.0 if i % 5 == 0 else 0.0) for i in range(n)]
        rows = []
        for i, d in enumerate(dates):
            p = prices[i]
            rows.append({
                "timestamp_ms": int(d.timestamp() * 1000),
                "datetime_vn": d.strftime("%Y-%m-%d 14:45:00"),
                "open": p - 200.0,
                "high": p + 500.0,
                "low": p - 500.0,
                "close": p,
                "volume": 2_000_000.0,
            })
        return pd.DataFrame(rows)

    def test_01_vnstock_book_indicators(self):
        df = self._make_sample_df(260)
        vni = self._make_sample_df(260, base_price=1100.0)
        sepa = compute_vnstock_indicator(df, "SEPA_STAGE2", {})
        rs = compute_vnstock_indicator(df, "RS_VNINDEX", {"period": 20}, vnindex_df=vni)
        bbw = compute_vnstock_indicator(df, "BB_WIDTH", {"period": 20, "std": 2.0})
        cmf = compute_vnstock_indicator(df, "CMF", {"period": 20})
        adx = compute_vnstock_indicator(df, "ADX", {"period": 14})
        disc = compute_vnstock_indicator(df, "DISC_EMA200", {"period": 200})

        self.assertEqual(len(sepa), 260)
        self.assertGreater(float(sepa.iloc[-1]), 0.5)
        self.assertTrue(np.isfinite(float(rs.iloc[-1])))
        self.assertGreater(float(bbw.iloc[-1]), 0.0)
        self.assertTrue(-1.0 <= float(cmf.iloc[-1]) <= 1.0)
        self.assertTrue(0.0 <= float(adx.iloc[-1]) <= 100.0)
        self.assertGreater(float(disc.iloc[-1]), 0.0)

    def test_02_tplus_2_5_lock_and_lot_100(self):
        # Tạo kịch bản mua tại phiên 31, giảm mạnh phiên 32 (T+1) -> phải bị khóa T+2, đến phiên 33 (T+2) mới bán được
        df = self._make_sample_df(45, base_price=20000.0)
        # Ép phiên 31 mua, phiên 32 (T+1) sập -10%, phiên 33 (T+2) giữ giá thấp
        df.loc[32, "low"] = 18000.0
        df.loc[32, "close"] = 18500.0
        df.loc[33, "open"] = 18500.0
        df.loc[33, "low"] = 18200.0
        df.loc[33, "close"] = 18400.0

        # Chỉ cho mua đúng 1 phiên trước nến 31 bằng cách tăng đột biến volume ở nến 30
        df.loc[30, "volume"] = 50_000_000.0
        df.loc[31, "open"] = float(df.loc[30, "close"])
        df.loc[32, "low"] = float(df.loc[31, "open"]) * 0.88
        df.loc[32, "close"] = float(df.loc[31, "open"]) * 0.90
        bt = VnStockBacktester(initial_capital=100_000_000.0, enforce_t2=True, lot_size=100)
        buy_c = [VnRuleCondition("BUY", "VOL_RATIO", "gt", {"period": 20}, threshold=3.0, label="VolSpike")]
        trades = bt.run(df, buy_c, [], timeframe="1d", stop_loss_pct=5.0)

        self.assertGreater(trades["tplus_blocked_count"], 0, "Phải ghi nhận bị khóa bán ở phiên T+1")
        for t in trades["trades"]:
            self.assertEqual(t["shares"] % 100, 0, "Số cổ phiếu phải là bội số 100")
            self.assertGreaterEqual(t["holding_days"], 2, "Không được bán trước T+2")

    def test_03_floor_locked_blocks_exit(self):
        df = self._make_sample_df(40, base_price=20000.0)
        # Từ phiên 33 trở đi bị nhốt sàn trắng bên mua (-7% HOSE, O=H=L=C)
        for k in range(33, 36):
            prev_c = float(df.loc[k - 1, "close"])
            fl = round(prev_c * 0.93, 0)
            df.loc[k, ["open", "high", "low", "close"]] = fl

        df.loc[30, "volume"] = 50_000_000.0
        df.loc[31, "open"] = float(df.loc[30, "close"])
        for k in range(33, 36):
            prev_c = float(df.loc[k - 1, "close"])
            fl = round(prev_c * 0.93, 0)
            df.loc[k, ["open", "high", "low", "close"]] = fl
        bt = VnStockBacktester(initial_capital=100_000_000.0, exchange="hose", enforce_t2=True)
        buy_c = [VnRuleCondition("BUY", "VOL_RATIO", "gt", {"period": 20}, threshold=3.0)]
        res = bt.run(df, buy_c, [], timeframe="1d", stop_loss_pct=5.0)
        self.assertGreater(res["floor_blocked_count"], 0, "Phải chặn bán khi cổ phiếu bị nhốt sàn cứng HOSE -7%")

    def test_04_vnstock_api_end_to_end_and_spot_intact(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            db = DatabaseManager(tmp_p / "test.db")
            store = ParquetCandleStore(tmp_p / "parquet")
            # Seed fake FPT & VNINDEX data
            df_fpt = self._make_sample_df(160, base_price=100000.0)
            df_vni = self._make_sample_df(160, base_price=1200.0)
            store.save_ohlcv("vnstock", "hose", "FPT", "1d", df_fpt)
            store.save_ohlcv("vnstock", "hose", "VNINDEX", "1d", df_vni)

            app = create_app(db=db, store=store)
            client = TestClient(app)

            r_ui = client.get("/vnstock")
            self.assertEqual(r_ui.status_code, 200)
            self.assertIn("Chứng khoán VN", r_ui.text)

            r_ov = client.get("/api/vnstock/overview")
            self.assertEqual(r_ov.status_code, 200)
            self.assertIsNotNone(r_ov.json()["vni_summary"])

            r_bt = client.post("/api/vnstock/backtest", json={
                "exchange": "hose",
                "symbol": "FPT",
                "timeframe": "1d",
                "initial_capital": 100000000,
                "sizing_mode": "adaptive_vni",
                "min_trades": 1,
                "buy_specs": {"buy_price_vs_ema": {"enabled": True, "locked": True, "fixed": 20, "direction": "above"}},
                "sell_specs": {"sell_trailing_pct": {"enabled": True, "locked": True, "fixed": 7}},
            })
            self.assertEqual(r_bt.status_code, 200)
            data = r_bt.json()
            self.assertGreaterEqual(data["passed_count"], 1)

            # Analyze Top 10
            r_opt = client.post("/api/vnstock/analyze-top10", json={
                "top_results": data["results"][:3],
                "current_request": {"symbol": "FPT", "timeframe": "1d", "buy_specs": {}, "sell_specs": {}},
            })
            self.assertEqual(r_opt.status_code, 200)
            self.assertEqual(len(r_opt.json()["proposals"]), 3)

            # Spot UI vẫn nguyên vẹn 200 OK
            r_spot = client.get("/")
            self.assertEqual(r_spot.status_code, 200)


if __name__ == "__main__":
    print("=== KIỂM CHỨNG MODULE CHỨNG KHOÁN VIỆT NAM (CKVN) ===")
    unittest.main(verbosity=2)
