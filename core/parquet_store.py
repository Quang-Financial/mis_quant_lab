from pathlib import Path
from typing import Dict, Optional, Tuple

import pandas as pd

from config import LOCAL_TZ, PARQUET_DIR

REQUIRED_COLS = ["timestamp_ms", "open", "high", "low", "close", "volume"]

TIMEFRAME_MS_MAP = {
    "1h": 3_600_000,
    "4h": 14_400_000,
    "1d": 86_400_000,
    "1w": 604_800_000,
}


import os, threading

class ParquetCandleStore:
    def __init__(self, base_dir: Path = PARQUET_DIR):
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self._write_lock = threading.Lock()

    def get_file_path(self, module: str, exchange: str, symbol: str, timeframe: str) -> Path:
        safe_symbol = symbol.strip().upper().replace("/", "_")
        mod_dir = self.base_dir / module.lower() / exchange.lower()
        mod_dir.mkdir(parents=True, exist_ok=True)
        return mod_dir / f"{safe_symbol}_{timeframe}.parquet"

    def get_last_timestamp_ms(self, module: str, exchange: str, symbol: str, timeframe: str) -> Optional[int]:
        path = self.get_file_path(module, exchange, symbol, timeframe)
        if not path.exists():
            return None
        df = pd.read_parquet(path, columns=["timestamp_ms"])
        if df.empty:
            return None
        return int(df["timestamp_ms"].max())

    def save_ohlcv(
        self,
        module: str,
        exchange: str,
        symbol: str,
        timeframe: str,
        new_df: pd.DataFrame,
    ) -> Tuple[Path, int, int]:
        if new_df is None or new_df.empty:
            path = self.get_file_path(module, exchange, symbol, timeframe)
            existing_len = len(pd.read_parquet(path)) if path.exists() else 0
            return path, 0, existing_len

        for col in REQUIRED_COLS:
            if col not in new_df.columns:
                raise ValueError(f"Thiếu cột bắt buộc '{col}' trong dữ liệu nến.")

        clean_new = new_df[REQUIRED_COLS].copy()
        clean_new["timestamp_ms"] = clean_new["timestamp_ms"].astype("int64")
        for col in ["open", "high", "low", "close", "volume"]:
            clean_new[col] = clean_new[col].astype("float64")

        path = self.get_file_path(module, exchange, symbol, timeframe)
        with self._write_lock:
            prev_count = 0
            if path.exists():
                old_df = pd.read_parquet(path)
                prev_count = len(old_df)
                combined = pd.concat([old_df[REQUIRED_COLS], clean_new], ignore_index=True)
            else:
                combined = clean_new

            combined = (
                combined.drop_duplicates(subset=["timestamp_ms"], keep="last")
                .sort_values("timestamp_ms")
                .reset_index(drop=True)
            )
            # Thêm cột datetime giờ Việt Nam (UTC+7) để kiểm tra trực quan
            combined["datetime_vn"] = (
                pd.to_datetime(combined["timestamp_ms"], unit="ms", utc=True)
                .dt.tz_convert(LOCAL_TZ)
                .dt.strftime("%Y-%m-%d %H:%M:%S")
            )

            tmp_path = path.with_name(f".{path.name}.{threading.get_ident()}.tmp")
            combined.to_parquet(tmp_path, index=False)
            os.replace(tmp_path, path)
            rows_added = max(0, len(combined) - prev_count)
            return path, rows_added, len(combined)

    def load_ohlcv(self, module: str, exchange: str, symbol: str, timeframe: str) -> pd.DataFrame:
        path = self.get_file_path(module, exchange, symbol, timeframe)
        if not path.exists():
            return pd.DataFrame(columns=REQUIRED_COLS + ["datetime_vn"])
        return pd.read_parquet(path)

    def audit_ohlcv_quality(self, df: pd.DataFrame, timeframe: str) -> Dict:
        if df.empty:
            return {"ok": False, "reason": "Bảng dữ liệu rỗng", "rows": 0}

        dup_count = int(df["timestamp_ms"].duplicated().sum())
        is_monotonic = bool(df["timestamp_ms"].is_monotonic_increasing)
        has_nan = bool(df[REQUIRED_COLS].isna().any().any())
        invalid_ohlc = int(((df["high"] < df["low"]) | (df["close"] <= 0)).sum())

        gap_count = 0
        expected_step = TIMEFRAME_MS_MAP.get(timeframe)
        if expected_step and len(df) > 1:
            diffs = df["timestamp_ms"].diff().dropna()
            gap_count = int((diffs > expected_step).sum())

        ok = (dup_count == 0) and is_monotonic and (not has_nan) and (invalid_ohlc == 0)
        return {
            "ok": ok,
            "rows": len(df),
            "duplicates": dup_count,
            "monotonic_increasing": is_monotonic,
            "has_nan": has_nan,
            "invalid_ohlc": invalid_ohlc,
            "gaps_detected": gap_count,
            "first_vn": str(df["datetime_vn"].iloc[0]),
            "last_vn": str(df["datetime_vn"].iloc[-1]),
        }
