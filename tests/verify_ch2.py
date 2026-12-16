import math
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd
from openpyxl import load_workbook

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from core.indicators.registry import compute_indicator, list_indicator_metadata
from modules.spot.backtester import RuleCondition, SpotBacktester
from modules.spot.excel_exporter import export_backtest_to_excel
from modules.spot.optimizer import SpotOptimizer


def make_synthetic_ohlcv(n_bars: int = 240, step_ms: int = 14_400_000, seed_shift: float = 0.0) -> pd.DataFrame:
    rows = []
    start_ms = 1_750_000_000_000
    price = 50000.0
    for i in range(n_bars):
        # Tạo xu hướng tăng kèm nhịp sóng hồi rõ ràng để kích hoạt EMA + RSI
        trend = 120.0
        wave = math.sin((i + seed_shift) * 0.35) * 1800.0
        o = max(1000.0, price)
        c = max(1000.0, 50000.0 + i * trend + wave)
        h = max(o, c) + 350.0
        l = min(o, c) - 320.0
        vol = 1500.0 + (i % 5) * 300.0
        ts = start_ms + i * step_ms
        rows.append([ts, round(o, 2), round(h, 2), round(l, 2), round(c, 2), round(vol, 2)])
        price = c
    df = pd.DataFrame(rows, columns=["timestamp_ms", "open", "high", "low", "close", "volume"])
    df["datetime_vn"] = pd.to_datetime(df["timestamp_ms"], unit="ms", utc=True).dt.tz_convert("Asia/Ho_Chi_Minh").dt.strftime("%Y-%m-%d %H:%M:%S")
    return df


class TestChapter2BacktestEngine(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="mis_ch2_test_"))

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_indicator_registry_and_math(self):
        meta = list_indicator_metadata()
        keys = {m["key"] for m in meta}
        self.assertTrue({"EMA", "RSI", "VOL_RATIO", "ATR", "MACD_HIST", "MFI", "BB_PCT"}.issubset(keys))

        # Kiểm chứng công thức EMA(3) thủ công
        df = pd.DataFrame({"close": [10.0, 12.0, 14.0, 16.0], "high": [10, 12, 14, 16], "low": [10, 12, 14, 16], "open": [10, 12, 14, 16], "volume": [100, 100, 100, 100]})
        ema3 = compute_indicator(df, "EMA", {"period": 3})
        k = 2.0 / (3 + 1)
        expected = [10.0]
        for p in [12.0, 14.0, 16.0]:
            expected.append(p * k + expected[-1] * (1 - k))
        for a, b in zip(ema3.tolist(), expected):
            self.assertAlmostEqual(a, b, places=6)

        rsi14 = compute_indicator(make_synthetic_ohlcv(80), "RSI", {"period": 14})
        self.assertTrue((rsi14 >= 0).all() and (rsi14 <= 100).all())

    def test_02_zero_lookahead_bias(self):
        full_df = make_synthetic_ohlcv(220)
        cut_idx = 150
        short_df = full_df.iloc[:cut_idx].copy()

        # Biến động cực mạnh ở tương lai (sau nến 150) để thử xem có rò rỉ về quá khứ không
        wild_df = full_df.copy()
        wild_df.loc[cut_idx:, "close"] *= 3.5
        wild_df.loc[cut_idx:, "high"] *= 3.5
        wild_df.loc[cut_idx:, "low"] *= 0.2

        bt = SpotBacktester(initial_capital=10000.0)
        buy_c = [
            RuleCondition("BUY", "EMA", "ema_gt", {"period": 10}, compare_params={"period": 30}, label="EMA10>EMA30"),
            RuleCondition("BUY", "RSI", "lt", {"period": 14}, threshold=55.0, label="RSI<55"),
        ]
        sell_c = [RuleCondition("SELL", "EMA", "ema_cross_below", {"period": 10}, compare_params={"period": 30}, label="EMA10<EMA30")]

        res_short = bt.run(short_df, buy_c, sell_c, timeframe="4h", stop_loss_pct=3.0, trailing_atr_mult=1.5)
        res_wild = bt.run(wild_df, buy_c, sell_c, timeframe="4h", stop_loss_pct=3.0, trailing_atr_mult=1.5)

        cutoff_time = str(short_df["datetime_vn"].iloc[-1])
        trades_short = [t for t in res_short["trades"] if t["exit_time"] < cutoff_time]
        trades_wild = [t for t in res_wild["trades"] if t["exit_time"] < cutoff_time]

        self.assertGreater(len(trades_short), 0)
        self.assertEqual(trades_short, trades_wild)

    def test_03_optimizer_grid_and_walk_forward(self):
        df = make_synthetic_ohlcv(240)
        opt = SpotOptimizer(SpotBacktester(initial_capital=10000.0))
        grid = {
            "ema_fast": {"locked": True, "fixed": 10},
            "ema_slow": {"locked": True, "fixed": 30},
            "rsi_buy": {"locked": False, "min": 40, "max": 55, "step": 5, "fixed": 45},
            "vol_mult": {"locked": True, "fixed": 1.0, "optional": True},
            "trailing_atr": {"locked": True, "fixed": 2.0},
            "stop_loss": {"locked": True, "fixed": 5.0},
        }
        out = opt.run_grid_or_manual(df, timeframe="4h", param_grid=grid, min_trades=2, use_walk_forward=True)
        self.assertEqual(out["total_tested"], 8)  # 4 RSI * 2 optional Vol
        self.assertTrue(out["walk_forward_applied"])
        self.assertGreater(out["passed_count"], 0)

        # Kiểm tra signal hiện tại
        best = out["results"][0]
        sig = opt.backtester.inspect_current_signal(
            df,
            [RuleCondition("BUY", "EMA", "ema_gt", {"period": 10}, compare_params={"period": 30}, label="EMA10>EMA30")],
        )
        self.assertIn("checklist", sig)
        self.assertEqual(sig["total_conditions"], 1)
        self.assertGreaterEqual(best["score"], 0.0)

    def test_04_macro_timeframe_weekly_accepts_few_trades(self):
        df = make_synthetic_ohlcv(120, step_ms=604_800_000)
        opt = SpotOptimizer(SpotBacktester(initial_capital=10000.0))
        grid = {
            "ema_fast": {"locked": True, "fixed": 8},
            "ema_slow": {"locked": True, "fixed": 21},
            "rsi_buy": {"locked": True, "fixed": 52},
            "trailing_atr": {"locked": True, "fixed": 2.5},
            "stop_loss": {"locked": True, "fixed": 8.0},
        }
        out = opt.run_grid_or_manual(df, timeframe="1w", param_grid=grid, use_walk_forward=True)
        self.assertFalse(out["walk_forward_applied"])  # Khung Tuần tự tắt Walk-Forward 70/30
        self.assertEqual(out["min_trades_threshold"], 2)
        self.assertGreaterEqual(out["passed_count"], 1)

    def test_05_excel_3_sheet_export(self):
        df = make_synthetic_ohlcv(200)
        opt = SpotOptimizer(SpotBacktester(initial_capital=10000.0))
        grid = {
            "ema_fast": {"locked": True, "fixed": 10},
            "ema_slow": {"locked": True, "fixed": 30},
            "rsi_buy": {"locked": False, "min": 45, "max": 50, "step": 5, "fixed": 45},
            "trailing_atr": {"locked": True, "fixed": 2.0},
            "stop_loss": {"locked": True, "fixed": 5.0},
        }
        out = opt.run_grid_or_manual(df, timeframe="4h", param_grid=grid, min_trades=1)
        xlsx_path = self.tmp_dir / "test_export.xlsx"
        export_backtest_to_excel(out["results"], xlsx_path, exchange="Binance", symbol="BTC/USDT", top_n=10)
        self.assertTrue(xlsx_path.exists())

        wb = load_workbook(xlsx_path)
        self.assertEqual(wb.sheetnames, ["1_Tong_Hop_Cau_Hinh", "2_Chi_Tiet_Lenh_Mua_Ban", "3_Nguyen_Ly_Va_Diem_Toi_Uu"])
        self.assertGreaterEqual(wb["1_Tong_Hop_Cau_Hinh"].max_row, 2)
        self.assertGreaterEqual(wb["2_Chi_Tiet_Lenh_Mua_Ban"].max_row, 2)
        self.assertGreaterEqual(wb["3_Nguyen_Ly_Va_Diem_Toi_Uu"].max_row, 2)


if __name__ == "__main__":
    print("=== CHƯƠNG TRÌNH KIỂM CHỨNG TOÁN HỌC & BACKTEST CHẶNG 2 ===")
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestChapter2BacktestEngine)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
