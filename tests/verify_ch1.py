import math
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

# Đảm bảo import được từ thư mục gốc dự án
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from core.database import DatabaseManager
from core.parquet_store import ParquetCandleStore, TIMEFRAME_MS_MAP
from modules.spot.data_fetcher import SpotDataFetcher


class MockExchangeClient:
    """Giả lập sàn Binance trả về dữ liệu nến liên tục để kiểm chứng logic phân trang & nối tiếp."""

    def __init__(self, start_ms: int, total_bars: int = 120, step_ms: int = 14_400_000):
        self.bars = []
        price = 90000.0
        for i in range(total_bars):
            ts = start_ms + i * step_ms
            o = price
            c = o + math.sin(i * 0.3) * 450 + 50
            h = max(o, c) + 220.0
            l = min(o, c) - 210.0
            v = 1200.0 + (i % 7) * 150.0
            self.bars.append([ts, round(o, 2), round(h, 2), round(l, 2), round(c, 2), round(v, 2)])
            price = c

    def fetch_ohlcv(self, symbol: str, timeframe: str = "4h", since: int = 0, limit: int = 1000):
        filtered = [b for b in self.bars if b[0] >= since]
        return filtered[:limit]


class TestChapter1DataLayer(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="mis_ch1_test_"))
        self.db = DatabaseManager(self.tmp_dir / "test.db")
        self.store = ParquetCandleStore(self.tmp_dir / "parquet")

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_01_watchlist_add_remove_custom_coin(self):
        self.db.seed_default_watchlist()
        initial = self.db.list_symbols("spot")
        self.assertEqual(len(initial), 3)

        # Thêm coin mới bất kỳ
        self.db.add_symbol("spot", "binance", "sui/usdt")
        after_add = self.db.list_symbols("spot")
        symbols = [x["symbol"] for x in after_add]
        self.assertIn("SUI/USDT", symbols)

        # Xóa coin
        deleted = self.db.remove_symbol("spot", "binance", "SUI/USDT")
        self.assertEqual(deleted, 1)
        self.assertNotIn("SUI/USDT", [x["symbol"] for x in self.db.list_symbols("spot")])

    def test_02_initial_fetch_pagination_and_audit(self):
        # Giả lập 120 nến 4H, mỗi lần gọi chỉ lấy tối đa 50 nến để test phân trang
        step = TIMEFRAME_MS_MAP["4h"]
        start_ms = 1_760_000_000_000
        mock_client = MockExchangeClient(start_ms=start_ms, total_bars=120, step_ms=step)
        fetcher = SpotDataFetcher(db=self.db, store=self.store, exchange_clients={"binance": mock_client})

        df = fetcher.fetch_ohlcv_range("binance", "BTC/USDT", "4h", since_ms=start_ms, until_ms=start_ms + 125 * step, limit_per_call=50)
        self.assertEqual(len(df), 120)

        path, added, total = self.store.save_ohlcv("spot", "binance", "BTC/USDT", "4h", df)
        self.assertTrue(path.exists())
        self.assertEqual(added, 120)
        self.assertEqual(total, 120)

        loaded = self.store.load_ohlcv("spot", "binance", "BTC/USDT", "4h")
        audit = self.store.audit_ohlcv_quality(loaded, "4h")
        self.assertTrue(audit["ok"])
        self.assertEqual(audit["duplicates"], 0)
        self.assertEqual(audit["gaps_detected"], 0)
        self.assertTrue(audit["monotonic_increasing"])

    def test_03_incremental_sync_no_duplicates(self):
        step = TIMEFRAME_MS_MAP["4h"]
        start_ms = 1_760_000_000_000
        # Lần 1: sàn có 80 nến
        mock_client = MockExchangeClient(start_ms=start_ms, total_bars=80, step_ms=step)
        fetcher = SpotDataFetcher(db=self.db, store=self.store, exchange_clients={"binance": mock_client})

        df1 = fetcher.fetch_ohlcv_range("binance", "ETH/USDT", "4h", since_ms=start_ms, until_ms=start_ms + 200 * step)
        self.store.save_ohlcv("spot", "binance", "ETH/USDT", "4h", df1)

        # Lần 2: sàn có thêm 15 nến mới (tổng 95 nến), sync nối tiếp từ last_ts
        mock_client_v2 = MockExchangeClient(start_ms=start_ms, total_bars=95, step_ms=step)
        fetcher_v2 = SpotDataFetcher(db=self.db, store=self.store, exchange_clients={"binance": mock_client_v2})
        last_ts = self.store.get_last_timestamp_ms("spot", "binance", "ETH/USDT", "4h")
        self.assertEqual(last_ts, start_ms + 79 * step)

        df2 = fetcher_v2.fetch_ohlcv_range("binance", "ETH/USDT", "4h", since_ms=last_ts, until_ms=start_ms + 200 * step)
        _, added2, total2 = self.store.save_ohlcv("spot", "binance", "ETH/USDT", "4h", df2)
        self.assertEqual(added2, 15)
        self.assertEqual(total2, 95)

        loaded = self.store.load_ohlcv("spot", "binance", "ETH/USDT", "4h")
        audit = self.store.audit_ohlcv_quality(loaded, "4h")
        self.assertTrue(audit["ok"])
        self.assertEqual(audit["duplicates"], 0)
        self.assertEqual(audit["gaps_detected"], 0)

    def test_04_module_isolation_spot_vs_futures(self):
        step = TIMEFRAME_MS_MAP["1d"]
        start_ms = 1_760_000_000_000
        mock_client = MockExchangeClient(start_ms=start_ms, total_bars=10, step_ms=step)
        fetcher = SpotDataFetcher(db=self.db, store=self.store, exchange_clients={"binance": mock_client})
        df = fetcher.fetch_ohlcv_range("binance", "SOL/USDT", "1d", since_ms=start_ms, until_ms=start_ms + 20 * step)
        spot_path, _, _ = self.store.save_ohlcv("spot", "binance", "SOL/USDT", "1d", df)
        futures_path = self.store.get_file_path("futures", "binance", "SOL/USDT", "1d")

        self.assertNotEqual(spot_path, futures_path)
        self.assertIn("spot", str(spot_path))
        self.assertIn("futures", str(futures_path))


if __name__ == "__main__":
    print("=== CHƯƠNG TRÌNH KIỂM CHỨNG DỮ LIỆU CHẶNG 1 (MIS QUANT LAB) ===")
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(TestChapter1DataLayer)
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    sys.exit(0 if result.wasSuccessful() else 1)
