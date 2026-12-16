import io
import math
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
import openpyxl

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app import create_app
from core.database import DatabaseManager
from core.parquet_store import ParquetCandleStore, TIMEFRAME_MS_MAP
from modules.spot.data_fetcher import SpotDataFetcher


class MockApiExchangeClient:
    """Giả lập dữ liệu nến sàn tính đến thời điểm hiện tại cho kiểm thử API toàn luồng."""

    def __init__(self, total_bars: int = 240):
        self.bars_by_tf = {}
        now_ms = int(time.time() * 1000)
        for tf, tf_step in [("4h", TIMEFRAME_MS_MAP["4h"]), ("1d", TIMEFRAME_MS_MAP["1d"])]:
            bars = []
            start_ms = (now_ms // tf_step) * tf_step - total_bars * tf_step
            price = 2.15
            for i in range(total_bars):
                ts = start_ms + i * tf_step
                o = price
                c = max(0.2, o + math.sin(i * 0.28) * 0.12 + 0.005)
                h = max(o, c) + 0.04
                l = max(0.1, min(o, c) - 0.04)
                v = 10000.0 + (i % 9) * 1500.0
                bars.append([ts, round(o, 4), round(h, 4), round(l, 4), round(c, 4), round(v, 2)])
                price = c
            self.bars_by_tf[tf] = bars

    def fetch_ohlcv(self, symbol: str, timeframe: str = "4h", since: int = 0, limit: int = 1000):
        bars = self.bars_by_tf.get(timeframe, self.bars_by_tf["4h"])
        filtered = [b for b in bars if b[0] >= since]
        return filtered[:limit]


class TestChapter3ApiEndToEnd(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="mis_ch3_test_"))
        self.db = DatabaseManager(self.tmp_dir / "test.db")
        self.store = ParquetCandleStore(self.tmp_dir / "parquet")
        self.mock_client = MockApiExchangeClient()
        self.fetcher = SpotDataFetcher(
            db=self.db,
            store=self.store,
            exchange_clients={"binance": self.mock_client},
        )
        self.app = create_app(db=self.db, store=self.store, fetcher=self.fetcher)
        self.client = TestClient(self.app)

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_ui_and_indicators_metadata(self):
        r_ui = self.client.get("/")
        self.assertEqual(r_ui.status_code, 200)
        self.assertIn("MIS Quant Lab", r_ui.text)

        r_ind = self.client.get("/api/spot/indicators")
        self.assertEqual(r_ind.status_code, 200)
        indicators = r_ind.json()["indicators"]
        self.assertGreaterEqual(len(indicators), 6)
        keys = {ind["key"] for ind in indicators}
        self.assertIn("EMA", keys)
        self.assertIn("RSI", keys)

    def test_02_watchlist_sync_overview_and_delete(self):
        r_add = self.client.post(
            "/api/spot/watchlist",
            json={
                "exchange": "binance",
                "symbol": "SUI/USDT",
                "sync_now": True,
                "timeframes": ["4h", "1d"],
                "lookback_days": 30,
            },
        )
        self.assertEqual(r_add.status_code, 200)
        self.assertTrue(r_add.json()["ok"])

        r_ov = self.client.get("/api/spot/overview")
        self.assertEqual(r_ov.status_code, 200)
        radar = r_ov.json()["radar"]
        sui_rows = [x for x in radar if x["symbol"] == "SUI/USDT"]
        self.assertEqual(len(sui_rows), 1)
        self.assertGreater(sui_rows[0]["rows_cached"], 0)
        self.assertIsNotNone(sui_rows[0]["price"])

        # Thêm và xóa thử 1 đồng khác
        self.client.post(
            "/api/spot/watchlist",
            json={"exchange": "binance", "symbol": "DOGE/USDT", "sync_now": False},
        )
        r_del = self.client.delete("/api/spot/watchlist", params={"exchange": "binance", "symbol": "DOGE/USDT"})
        self.assertEqual(r_del.status_code, 200)
        self.assertTrue(r_del.json()["ok"])

    def test_03_backtest_export_excel_and_chart_data(self):
        # Đồng bộ SUI/USDT trước (40 ngày ~ 240 nến 4h)
        r_sync = self.client.post(
            "/api/spot/sync",
            json={"exchange": "binance", "symbol": "SUI/USDT", "timeframe": "4h", "lookback_days": 40},
        )
        self.assertEqual(r_sync.status_code, 200)

        # Chạy Backtest Grid đúng cấu trúc UI gửi lên
        r_bt = self.client.post(
            "/api/spot/backtest",
            json={
                "exchange": "binance",
                "symbol": "SUI/USDT",
                "timeframe": "4h",
                "initial_capital": 10000.0,
                "fee_pct": 0.1,
                "slippage_pct": 0.02,
                "min_trades": 2,
                "max_mdd_abs": 60.0,
                "use_walk_forward": True,
                "param_grid": {
                    "ema_fast": {"locked": False, "min": 8, "max": 12, "step": 4, "fixed": 8},
                    "ema_slow": {"locked": True, "fixed": 26},
                    "rsi_buy": {"locked": False, "min": 45, "max": 55, "step": 10, "fixed": 50},
                    "vol_mult": {"locked": True, "fixed": 1.2, "optional": True},
                    "trailing_atr": {"locked": True, "fixed": 2.0},
                    "stop_loss": {"locked": True, "fixed": 8.0},
                },
            },
        )
        self.assertEqual(r_bt.status_code, 200)
        bt_data = r_bt.json()
        self.assertIn("results", bt_data)
        self.assertIn("total_tested", bt_data)
        self.assertIn("passed_count", bt_data)
        self.assertGreater(len(bt_data["results"]), 0)

        # Xuất Excel 3 sheet từ cache kết quả vừa chạy
        r_xlsx = self.client.post(
            "/api/spot/export-excel",
            json={"exchange": "binance", "symbol": "SUI/USDT", "top_n": 10},
        )
        self.assertEqual(r_xlsx.status_code, 200)
        wb = openpyxl.load_workbook(io.BytesIO(r_xlsx.content))
        self.assertEqual(
            wb.sheetnames,
            ["1_Tong_Hop_Cau_Hinh", "2_Chi_Tiet_Lenh_Mua_Ban", "3_Nguyen_Ly_Va_Diem_Toi_Uu"],
        )

        # Lấy dữ liệu biểu đồ & checklist tín hiệu Bước 3
        r_chart = self.client.get(
            "/api/spot/chart-data",
            params={"exchange": "binance", "symbol": "SUI/USDT", "timeframe": "4h", "ema_fast": 8, "ema_slow": 26, "limit": 60},
        )
        self.assertEqual(r_chart.status_code, 200)
        chart_data = r_chart.json()
        self.assertEqual(len(chart_data["candles"]), 60)
        self.assertIn("signal_status", chart_data)
        self.assertIn("checklist", chart_data["signal_status"])

    def test_04_trackers_crud_and_telegram_settings(self):
        # Tạo Tracker Bước 4
        r_create = self.client.post(
            "/api/spot/trackers",
            json={
                "config_name": "SUI EMA8/26",
                "exchange": "binance",
                "symbol": "SUI/USDT",
                "timeframe": "4h",
                "params": {"ema_fast": 8, "ema_slow": 26},
                "telegram_enabled": True,
            },
        )
        self.assertEqual(r_create.status_code, 200)
        tid = r_create.json()["id"]

        r_list = self.client.get("/api/spot/trackers")
        self.assertEqual(r_list.status_code, 200)
        self.assertEqual(len(r_list.json()["trackers"]), 1)

        # Cập nhật trạng thái Tracker
        r_upd = self.client.put(
            f"/api/spot/trackers/{tid}",
            json={"status": "Tạm dừng", "telegram_enabled": False},
        )
        self.assertEqual(r_upd.status_code, 200)

        r_del = self.client.delete(f"/api/spot/trackers/{tid}")
        self.assertEqual(r_del.status_code, 200)
        self.assertEqual(len(self.client.get("/api/spot/trackers").json()["trackers"]), 0)

        # Cài đặt Telegram (token phải được che khi đọc lại)
        r_tg_save = self.client.post(
            "/api/spot/settings/telegram",
            json={"bot_token": "1234567890:AAFakeTokenForTesting12345", "chat_id": "-100999888"},
        )
        self.assertEqual(r_tg_save.status_code, 200)

        r_tg_get = self.client.get("/api/spot/settings/telegram")
        self.assertEqual(r_tg_get.status_code, 200)
        tg = r_tg_get.json()
        self.assertTrue(tg["configured"])
        self.assertEqual(tg["chat_id"], "-100999888")
        self.assertIn("...", tg["bot_token_masked"])
        self.assertNotIn("AAFakeTokenForTesting", tg["bot_token_masked"])


if __name__ == "__main__":
    print("=== CHƯƠNG TRÌNH KIỂM CHỨNG API & WEB CHẶNG 3-4 (MIS QUANT LAB) ===")
    unittest.main(verbosity=2)
