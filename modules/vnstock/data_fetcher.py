from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import pandas as pd
import requests

from core.database import DatabaseManager
from core.parquet_store import ParquetCandleStore

VN_TZ = timezone(timedelta(hours=7))

INDEX_SYMBOLS = {"VNINDEX", "VN30", "HNXINDEX", "HNX30", "UPCOMINDEX", "UPINDEX"}

DEFAULT_VN_EXCHANGE_MAP = {
    "VNINDEX": "hose",
    "VN30": "hose",
    "FPT": "hose",
    "VCB": "hose",
    "HPG": "hose",
    "MWG": "hose",
    "SSI": "hose",
    "TCB": "hose",
    "MBB": "hose",
    "ACB": "hose",
    "VNM": "hose",
    "VIC": "hose",
    "VHM": "hose",
    "MSN": "hose",
    "GAS": "hose",
    "PNJ": "hose",
    "DGC": "hose",
    "GMD": "hose",
    "VCI": "hose",
    "SHS": "hnx",
    "PVS": "hnx",
    "CEO": "hnx",
    "IDC": "hnx",
    "MBS": "hnx",
    "VGI": "upcom",
    "BSR": "hose",
    "ACV": "upcom",
    "VEA": "upcom",
}

DEFAULT_VN_WATCHLIST = [
    {"exchange": "hose", "symbol": "VNINDEX"},
    {"exchange": "hose", "symbol": "FPT"},
    {"exchange": "hose", "symbol": "VCB"},
    {"exchange": "hose", "symbol": "HPG"},
    {"exchange": "hose", "symbol": "MWG"},
    {"exchange": "hose", "symbol": "SSI"},
    {"exchange": "hose", "symbol": "TCB"},
]


class VnStockDataFetcher:
    def __init__(self, db: DatabaseManager, store: ParquetCandleStore):
        self.db = db
        self.store = store
        self._fund_cache: Dict[str, Dict[str, Any]] = {}
        import threading
        self._tls = threading.local()
        self._breaker_lock = threading.Lock()
        self._ssi_fail_count = 0
        self._ssi_breaker_until = 0.0

    def _get_session(self) -> requests.Session:
        sess = getattr(self._tls, "session", None)
        if sess is None:
            from requests.adapters import HTTPAdapter
            sess = requests.Session()
            sess.mount("https://", HTTPAdapter(pool_connections=8, pool_maxsize=8))
            self._tls.session = sess
        return sess

    @staticmethod
    def latest_expected_hose_date_str(now_vn: Optional[datetime] = None) -> str:
        dt = now_vn or datetime.now(VN_TZ)
        # If weekday before 09:15, latest closed session is previous business day
        if dt.weekday() < 5 and (dt.hour < 9 or (dt.hour == 9 and dt.minute < 15)):
            dt = dt - timedelta(days=1)
        while dt.weekday() >= 5:
            dt = dt - timedelta(days=1)
        return dt.strftime("%Y-%m-%d")

    @staticmethod
    def is_hose_live_hours(now_vn: Optional[datetime] = None) -> bool:
        dt = now_vn or datetime.now(VN_TZ)
        if dt.weekday() >= 5:
            return False
        hm = dt.hour * 60 + dt.minute
        return (9 * 60 + 15) <= hm <= (15 * 60 + 15)

    def seed_default_watchlist(self) -> None:
        existing = self.db.list_symbols(module="vnstock", active_only=False)
        if existing:
            return
        for item in DEFAULT_VN_WATCHLIST:
            self.db.add_symbol("vnstock", item["exchange"], item["symbol"])

    def validate_symbol_and_exchange(self, symbol: str, requested_exchange: Optional[str] = None) -> Dict[str, Any]:
        import re as _re
        sym = (symbol or "").strip().upper()
        if not _re.fullmatch(r"[A-Z0-9]{2,10}", sym):
            raise ValueError("Mã cổ phiếu không hợp lệ (chỉ gồm 2–10 ký tự chữ/số, vd: FPT, MBB, VCI).")

        # Chặn trùng mã ở bất kỳ sàn nào trong Watchlist
        existing = self.db.list_symbols(module="vnstock", active_only=True)
        for item in existing:
            if str(item.get("symbol") or "").strip().upper() == sym:
                ex_have = str(item.get("exchange") or "hose").upper()
                raise ValueError(f"Mã {sym} đã có trong Watchlist (sàn {ex_have}). Mỗi cổ phiếu chỉ thuộc 1 sàn.")

        req_ex = (requested_exchange or "").strip().lower()
        if req_ex not in ("hose", "hnx", "upcom"):
            req_ex = "hose"

        detected_ex: Optional[str] = DEFAULT_VN_EXCHANGE_MAP.get(sym)
        if detected_ex is None:
            try:
                info_resp = self._ssi_get(f"https://iboard-query.ssi.com.vn/stock/{sym}", timeout=6)
                if info_resp.status_code == 200:
                    j = info_resp.json()
                    d = j.get("data") or {}
                    if isinstance(d, dict):
                        ex_raw = str(d.get("exchange") or "").strip().lower()
                        if ex_raw in ("hose", "hsx"):
                            detected_ex = "hose"
                        elif ex_raw in ("hnx",):
                            detected_ex = "hnx"
                        elif ex_raw in ("upcom",):
                            detected_ex = "upcom"
            except Exception:
                pass

        # Kiểm tra mã có dữ liệu giao dịch thực tế trên SSI không
        now_sec = int(datetime.now(timezone.utc).timestamp())
        from_sec = now_sec - 45 * 86400
        try:
            df_chk = self._fetch_ssi_1d(sym, from_sec, now_sec)
        except Exception as exc:
            raise ValueError(f"Không kết nối được SSI để xác thực mã {sym}: {exc}")

        if df_chk.empty:
            raise ValueError(f"Không tìm thấy mã '{sym}' trên SSI (HOSE/HNX/UPCOM). Vui lòng kiểm tra lại (ví dụ: MBB thay vì MB).")

        final_ex = detected_ex or req_ex
        return {
            "symbol": sym,
            "exchange": final_ex,
            "auto_corrected": bool(detected_ex and detected_ex != req_ex),
        }

    @staticmethod
    def infer_exchange(symbol: str, exchange: Optional[str] = None) -> str:
        if exchange and exchange.lower() in ("hose", "hnx", "upcom"):
            return exchange.lower()
        return DEFAULT_VN_EXCHANGE_MAP.get(symbol.strip().upper(), "hose")

    def _headers(self, user_agent: Optional[str] = None) -> Dict[str, str]:
        return {
            "User-Agent": user_agent or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Accept": "application/json, text/plain, */*",
            "Referer": "https://iboard.ssi.com.vn/",
            "Origin": "https://iboard.ssi.com.vn",
        }

    def _ssi_get(self, url: str, params: Optional[Dict[str, Any]] = None, timeout: int = 12):
        import time as _time
        with self._breaker_lock:
            if _time.monotonic() < self._ssi_breaker_until:
                raise RuntimeError("SSI API đang tạm nghỉ (Circuit Breaker), thử lại sau ít phút")
        uas = [
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Mozilla/5.0 (compatible; Google-Agent; +https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)",
        ]
        last_resp = None
        for ua in uas:
            try:
                r = self._get_session().get(url, params=params, headers=self._headers(ua), timeout=(2.5, 4.5))
                last_resp = r
                if r.status_code == 200:
                    with self._breaker_lock:
                        self._ssi_fail_count = 0
                    return r
            except Exception:
                continue
        with self._breaker_lock:
            self._ssi_fail_count += 1
            if self._ssi_fail_count >= 2:
                self._ssi_breaker_until = _time.monotonic() + 180.0
        if last_resp is None:
            raise RuntimeError(f"Không thể kết nối SSI API: {url}")
        return last_resp

    def _fetch_ssi_1d(self, sym: str, from_sec: int, to_sec: int) -> pd.DataFrame:
        url = "https://iboard-api.ssi.com.vn/statistics/charts/history"
        params = {
            "resolution": "1D",
            "symbol": sym,
            "from": from_sec,
            "to": to_sec,
        }
        resp = self._ssi_get(url, params=params, timeout=12)
        if resp.status_code != 200:
            raise RuntimeError(f"SSI API HTTP {resp.status_code}: {resp.text[:160]}")
        payload = resp.json()
        d = payload.get("data") or {}
        ts_list = d.get("t") or []
        if not ts_list:
            return pd.DataFrame(columns=["timestamp_ms", "open", "high", "low", "close", "volume"])

        o_list = d.get("o") or []
        h_list = d.get("h") or []
        l_list = d.get("l") or []
        c_list = d.get("c") or []
        v_list = d.get("v") or []

        rows = []
        for i in range(len(ts_list)):
            rows.append(
                {
                    "timestamp_ms": int(ts_list[i]) * 1000,
                    "open": float(o_list[i]),
                    "high": float(h_list[i]),
                    "low": float(l_list[i]),
                    "close": float(c_list[i]),
                    "volume": float(v_list[i]) if i < len(v_list) and v_list[i] is not None else 0.0,
                }
            )
        return pd.DataFrame(rows)

    def fetch_ohlcv_range(
        self,
        symbol: str,
        timeframe: str,
        since_ms: int,
        until_ms: Optional[int] = None,
    ) -> pd.DataFrame:
        sym = symbol.strip().upper()
        tf = timeframe.lower()
        if tf not in ("1d", "1w", "1h"):
            raise ValueError(f"Khung thời gian CKVN hỗ trợ 1d, 1w (nhận được: {timeframe})")

        from_sec = max(0, int(since_ms // 1000))
        to_sec = int((until_ms // 1000) if until_ms else datetime.now(timezone.utc).timestamp())

        df = self._fetch_ssi_1d(sym, from_sec, to_sec)
        if df.empty:
            return pd.DataFrame(columns=["timestamp_ms", "open", "high", "low", "close", "volume"])

        df = df.drop_duplicates(subset=["timestamp_ms"]).sort_values("timestamp_ms").reset_index(drop=True)

        # Chuẩn hóa đơn vị VNĐ cho cổ phiếu (SSI trả nghìn đồng, vd FPT 47.6 -> 47600)
        if sym not in INDEX_SYMBOLS:
            med_close = float(df["close"].median()) if not df.empty else 0.0
            if 0.0 < med_close < 1000.0:
                for col in ("open", "high", "low", "close"):
                    df[col] = (df[col] * 1000.0).round(0)

        # Nếu chọn khung 1W (Tuần), tổng hợp chuẩn xác từ nến 1D theo tuần kết thúc Thứ Sáu
        if tf == "1w" and not df.empty:
            dt_idx = pd.to_datetime(df["timestamp_ms"], unit="ms", utc=True).dt.tz_convert(VN_TZ)
            df_w = df.copy()
            df_w["_dt"] = dt_idx
            df_w = df_w.set_index("_dt")
            agg = df_w.resample("W-FRI").agg({
                "timestamp_ms": "last",
                "open": "first",
                "high": "max",
                "low": "min",
                "close": "last",
                "volume": "sum",
            }).dropna(subset=["close", "timestamp_ms"])
            agg["timestamp_ms"] = agg["timestamp_ms"].astype("int64")
            df = agg.reset_index(drop=True)

        return df

    def sync_symbol(
        self,
        exchange: str,
        symbol: str,
        timeframe: str = "1d",
        default_lookback_days: int = 1825,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        smart: bool = False,
    ) -> Dict[str, Any]:
        sym = symbol.strip().upper()
        ex = self.infer_exchange(sym, exchange)
        tf = timeframe.lower()
        last_ts = self.store.get_last_timestamp_ms("vnstock", ex, sym, tf)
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

        existing_df = self.store.load_ohlcv("vnstock", ex, sym, tf)
        first_ts = int(existing_df["timestamp_ms"].min()) if not existing_df.empty else None
        if smart and not existing_df.empty and not start_date and not end_date and not self.is_hose_live_hours():
            last_dt_str = str(existing_df["datetime_vn"].iloc[-1])[:10]
            if last_dt_str >= self.latest_expected_hose_date_str():
                audit = self.store.audit_ohlcv_quality(existing_df, tf)
                return {
                    "mode": "up_to_date_skip",
                    "symbol": sym,
                    "exchange": ex,
                    "timeframe": tf,
                    "rows_added": 0,
                    "total_rows": len(existing_df),
                    "audit": audit,
                }

        if req_since_ms is not None and (first_ts is None or req_since_ms < first_ts - 86_400_000):
            since_ms = req_since_ms
            mode = "range_backfill"
        elif last_ts is not None:
            since_ms = max(0, last_ts - 7 * 86_400_000)
            mode = "incremental"
        else:
            since_ms = req_since_ms if req_since_ms is not None else (now_ms - default_lookback_days * 86_400_000)
            mode = "full_initial"

        df_new = None
        if tf == "1w":
            df_1d_local = self.store.load_ohlcv("vnstock", ex, sym, "1d")
            if not df_1d_local.empty:
                last_1d_ts = int(df_1d_local["timestamp_ms"].max())
                first_1d_ts = int(df_1d_local["timestamp_ms"].min())
                if last_1d_ts >= until_ms - 5 * 86_400_000 and first_1d_ts <= since_ms + 7 * 86_400_000:
                    sub = df_1d_local[(df_1d_local["timestamp_ms"] >= since_ms) & (df_1d_local["timestamp_ms"] <= until_ms)].copy()
                    if not sub.empty:
                        sub["_dt"] = pd.to_datetime(sub["timestamp_ms"], unit="ms", utc=True).dt.tz_convert(VN_TZ)
                        sub = sub.set_index("_dt")
                        agg = sub.resample("W-FRI").agg({
                            "timestamp_ms": "last",
                            "open": "first",
                            "high": "max",
                            "low": "min",
                            "close": "last",
                            "volume": "sum",
                        }).dropna(subset=["close", "timestamp_ms"])
                        agg["timestamp_ms"] = agg["timestamp_ms"].astype("int64")
                        df_new = agg.reset_index(drop=True)
                        mode = f"{mode}_from_1d"
        if df_new is None:
            df_new = self.fetch_ohlcv_range(sym, tf, since_ms=since_ms, until_ms=until_ms)
        path, rows_added, total_rows = self.store.save_ohlcv("vnstock", ex, sym, tf, df_new)
        df_full = self.store.load_ohlcv("vnstock", ex, sym, tf)
        audit = self.store.audit_ohlcv_quality(df_full, tf)

        self.db.log_sync("vnstock", ex, sym, tf, rows_added, total_rows, status="OK" if audit["ok"] else "WARN")
        return {
            "mode": mode,
            "symbol": sym,
            "exchange": ex,
            "timeframe": tf,
            "rows_added": rows_added,
            "total_rows": total_rows,
            "parquet_path": str(path),
            "audit": audit,
        }

    def fetch_fundamental_snapshot(self, symbol: str) -> Dict[str, Any]:
        """
        Lấy chỉ số cơ bản từ SSI iBoard finance-indicator phục vụ chấm điểm
        Warren Buffett (ROE, Nợ/VCSH, Biên LN) & Benjamin Graham (P/E, P/B, Biên an toàn P/E * P/B <= 22.5).
        """
        sym = symbol.strip().upper()
        if sym in INDEX_SYMBOLS:
            return {"symbol": sym, "is_index": True, "available": False}

        cached = self._fund_cache.get(sym)
        if cached:
            return cached

        out: Dict[str, Any] = {
            "symbol": sym,
            "is_index": False,
            "available": False,
            "pe": None,
            "pb": None,
            "roe": None,
            "debt_to_equity": None,
            "buffett_grade": "Chưa có dữ liệu",
            "graham_pass": False,
        }
        try:
            url = f"https://iboard-api.ssi.com.vn/statistics/company/ssmi/finance-indicator?symbol={sym}&page=1&pageSize=10"
            r = self._ssi_get(url, timeout=6)
            if r.status_code == 200:
                items = (r.json().get("data") or [])
                if items:
                    d = items[0]
                    pe = d.get("pe")
                    pb = d.get("pb")
                    roe = d.get("roe")
                    de = d.get("debtOnEquity") or d.get("debtToEquity")
                    out["pe"] = round(float(pe), 2) if pe is not None else None
                    out["pb"] = round(float(pb), 2) if pb is not None else None
                    if roe is not None:
                        rv = float(roe)
                        out["roe"] = round(rv * 100.0 if abs(rv) <= 1.5 else rv, 1)
                    out["debt_to_equity"] = round(float(de), 2) if de is not None else None
                    out["available"] = any(x is not None for x in (out["pe"], out["pb"], out["roe"]))
        except Exception:
            pass

        roe_v = out["roe"]
        pe_v = out["pe"]
        pb_v = out["pb"]
        de_v = out["debt_to_equity"]

        b_pts = 0
        if roe_v is not None and roe_v >= 15.0:
            b_pts += 2
        elif roe_v is not None and roe_v >= 10.0:
            b_pts += 1
        if de_v is not None and de_v <= 1.2:
            b_pts += 1
        if pe_v is not None and 0 < pe_v <= 20.0:
            b_pts += 1

        if not out["available"]:
            out["buffett_grade"] = "Chưa tải BCTC"
        elif b_pts >= 3:
            out["buffett_grade"] = "A (Lợi thế tốt)"
        elif b_pts >= 2:
            out["buffett_grade"] = "B (Khá ổn)"
        else:
            out["buffett_grade"] = "C (Yếu / Định giá cao)"

        if pe_v is not None and pb_v is not None and pe_v > 0 and pb_v > 0:
            out["graham_pass"] = bool((pe_v * pb_v) <= 22.5)

        self._fund_cache[sym] = out
        return out
