import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import pandas as pd

from config import SUPPORTED_EXCHANGES, SUPPORTED_TIMEFRAMES
from core.database import DatabaseManager
from core.parquet_store import ParquetCandleStore


class SpotDataFetcher:
    """
    Bộ tải dữ liệu nến Crypto Spot (Binance, OKX, Coinbase) qua CCXT.
    Hỗ trợ tải lịch sử lần đầu và đồng bộ nối tiếp (Incremental Sync) về Parquet.
    """

    def __init__(
        self,
        db: Optional[DatabaseManager] = None,
        store: Optional[ParquetCandleStore] = None,
        exchange_clients: Optional[Dict[str, Any]] = None,
    ):
        self.db = db or DatabaseManager()
        self.store = store or ParquetCandleStore()
        self._clients = exchange_clients or {}

    def _get_client(self, exchange: str) -> Any:
        ex_key = exchange.strip().lower()
        if ex_key not in SUPPORTED_EXCHANGES:
            raise ValueError(f"Sàn '{exchange}' chưa được hỗ trợ. Hỗ trợ: {SUPPORTED_EXCHANGES}")
        if ex_key in self._clients:
            return self._clients[ex_key]

        try:
            import ccxt  # type: ignore
        except ImportError as exc:
            raise RuntimeError(
                "Chưa cài thư viện 'ccxt'. Chạy 'pip install -r requirements.txt' để tải dữ liệu thật từ sàn."
            ) from exc

        ex_class = getattr(ccxt, ex_key)
        client = ex_class({"enableRateLimit": True, "options": {"defaultType": "spot"}})
        self._clients[ex_key] = client
        return client

    def fetch_ohlcv_range(
        self,
        exchange: str,
        symbol: str,
        timeframe: str,
        since_ms: int,
        until_ms: Optional[int] = None,
        limit_per_call: int = 1000,
    ) -> pd.DataFrame:
        if timeframe not in SUPPORTED_TIMEFRAMES:
            raise ValueError(f"Khung '{timeframe}' không hợp lệ. Hỗ trợ: {SUPPORTED_TIMEFRAMES}")

        client = self._get_client(exchange)
        end_ms = until_ms or int(datetime.now(timezone.utc).timestamp() * 1000)
        cursor = since_ms
        all_rows: List[List[float]] = []

        while cursor < end_ms:
            batch = client.fetch_ohlcv(symbol, timeframe=timeframe, since=cursor, limit=limit_per_call)
            if not batch:
                break
            all_rows.extend(batch)
            last_ts = int(batch[-1][0])
            if last_ts <= cursor:
                break
            cursor = last_ts + 1
            if len(batch) < limit_per_call:
                break
            time.sleep(0.05)

        if not all_rows:
            return pd.DataFrame(columns=["timestamp_ms", "open", "high", "low", "close", "volume"])

        df = pd.DataFrame(all_rows, columns=["timestamp_ms", "open", "high", "low", "close", "volume"])
        df = df[df["timestamp_ms"] <= end_ms].reset_index(drop=True)
        return df

    def sync_symbol(
        self,
        exchange: str,
        symbol: str,
        timeframe: str,
        default_lookback_days: int = 365,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
    ) -> Dict:
        last_ts = self.store.get_last_timestamp_ms("spot", exchange, symbol, timeframe)
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        until_ms = now_ms
        if end_date:
            try:
                dt_end = datetime.strptime(end_date.strip(), "%Y-%m-%d").replace(hour=23, minute=59, second=59, tzinfo=timezone.utc)
                until_ms = min(now_ms, int(dt_end.timestamp() * 1000))
            except ValueError:
                pass

        req_since_ms: Optional[int] = None
        if start_date:
            try:
                dt_start = datetime.strptime(start_date.strip(), "%Y-%m-%d").replace(tzinfo=timezone.utc)
                req_since_ms = int(dt_start.timestamp() * 1000)
            except ValueError:
                pass

        existing_df = self.store.load_ohlcv("spot", exchange, symbol, timeframe)
        first_ts = int(existing_df["timestamp_ms"].min()) if not existing_df.empty else None

        rec_days_map = {"1M": 3650, "1w": 3650, "1d": 3650, "4h": 730, "1h": 365}
        effective_days = max(int(default_lookback_days or 365), rec_days_map.get(timeframe, 365))
        target_since_ms = now_ms - effective_days * 86_400_000
        min_full_rows = {"1M": 48, "1w": 180, "1d": 1200}
        needs_history_backfill = (
            timeframe in min_full_rows
            and first_ts is not None
            and len(existing_df) < min_full_rows[timeframe]
            and first_ts > target_since_ms + 45 * 86_400_000
        )

        if req_since_ms is not None and (first_ts is None or req_since_ms < first_ts - 86_400_000):
            since_ms = req_since_ms
            mode = "range_backfill"
        elif needs_history_backfill:
            since_ms = target_since_ms
            mode = "history_backfill"
        elif last_ts is not None:
            since_ms = last_ts
            mode = "incremental"
        else:
            since_ms = req_since_ms if req_since_ms is not None else target_since_ms
            mode = "full_initial"

        df_new = self.fetch_ohlcv_range(exchange, symbol, timeframe, since_ms=since_ms, until_ms=until_ms)
        path, rows_added, total_rows = self.store.save_ohlcv("spot", exchange, symbol, timeframe, df_new)
        df_full = self.store.load_ohlcv("spot", exchange, symbol, timeframe)
        audit = self.store.audit_ohlcv_quality(df_full, timeframe)

        self.db.log_sync("spot", exchange, symbol, timeframe, rows_added, total_rows, status="OK" if audit["ok"] else "WARN")
        return {
            "mode": mode,
            "symbol": symbol,
            "exchange": exchange,
            "timeframe": timeframe,
            "rows_added": rows_added,
            "total_rows": total_rows,
            "parquet_path": str(path),
            "audit": audit,
        }

    def add_and_sync_coin(
        self,
        symbol: str,
        exchange: str = "binance",
        timeframes: Optional[List[str]] = None,
        default_lookback_days: int = 365,
    ) -> List[Dict]:
        tfs = timeframes or ["4h", "1d"]
        self.db.add_symbol("spot", exchange, symbol)
        results = []
        for tf in tfs:
            res = self.sync_symbol(exchange, symbol, tf, default_lookback_days=default_lookback_days)
            results.append(res)
        return results
