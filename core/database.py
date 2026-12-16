import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from config import DB_PATH, DEFAULT_WATCHLIST


class DatabaseManager:
    def __init__(self, db_path: Path = DB_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS watchlist (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    module TEXT NOT NULL,
                    exchange TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    active INTEGER NOT NULL DEFAULT 1,
                    added_at TEXT NOT NULL,
                    UNIQUE(module, exchange, symbol)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sync_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    module TEXT NOT NULL,
                    exchange TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    timeframe TEXT NOT NULL,
                    rows_added INTEGER NOT NULL,
                    total_rows INTEGER NOT NULL,
                    status TEXT NOT NULL,
                    synced_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS trackers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    module TEXT NOT NULL DEFAULT 'spot',
                    config_name TEXT NOT NULL,
                    exchange TEXT NOT NULL DEFAULT 'binance',
                    symbol TEXT NOT NULL,
                    timeframe TEXT NOT NULL,
                    params_json TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL DEFAULT 'Đang chờ tín hiệu Mua',
                    entry_price REAL,
                    telegram_enabled INTEGER NOT NULL DEFAULT 1,
                    last_alert_ts TEXT,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS saved_presets (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    module TEXT NOT NULL DEFAULT 'spot',
                    name TEXT NOT NULL,
                    exchange TEXT NOT NULL DEFAULT 'binance',
                    symbol TEXT NOT NULL,
                    timeframe TEXT NOT NULL,
                    params_json TEXT NOT NULL DEFAULT '{}',
                    roi_pct REAL NOT NULL DEFAULT 0.0,
                    mdd_pct REAL NOT NULL DEFAULT 0.0,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS signal_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    module TEXT NOT NULL DEFAULT 'spot',
                    tracker_id INTEGER,
                    config_name TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    timeframe TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    price REAL,
                    summary TEXT NOT NULL DEFAULT '',
                    telegram_sent INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS backtest_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    module TEXT NOT NULL DEFAULT 'spot',
                    exchange TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    timeframe TEXT NOT NULL,
                    sizing_mode TEXT NOT NULL DEFAULT 'compound_100',
                    cooldown_bars INTEGER NOT NULL DEFAULT 0,
                    best_config_name TEXT NOT NULL DEFAULT '',
                    best_roi_pct REAL NOT NULL DEFAULT 0.0,
                    best_mdd_pct REAL NOT NULL DEFAULT 0.0,
                    best_score REAL NOT NULL DEFAULT 0.0,
                    best_pf REAL NOT NULL DEFAULT 0.0,
                    passed_count INTEGER NOT NULL DEFAULT 0,
                    total_tested INTEGER NOT NULL DEFAULT 0,
                    request_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def seed_default_watchlist(self) -> None:
        existing = self.list_symbols(module="spot", active_only=False)
        if existing:
            return
        for item in DEFAULT_WATCHLIST:
            self.add_symbol(
                module=item["module"],
                exchange=item["exchange"],
                symbol=item["symbol"],
            )

    def add_symbol(self, module: str, exchange: str, symbol: str) -> bool:
        clean_symbol = symbol.strip().upper()
        if "/" not in clean_symbol and module in ("spot", "futures"):
            raise ValueError(f"Mã crypto '{symbol}' phải có dạng BASE/QUOTE, ví dụ: SUI/USDT")
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO watchlist (module, exchange, symbol, active, added_at)
                VALUES (?, ?, ?, 1, ?)
                ON CONFLICT(module, exchange, symbol) DO UPDATE SET active = 1
                """,
                (module.lower(), exchange.lower(), clean_symbol, now),
            )
            conn.commit()
        return True

    def remove_symbol(self, module: str, exchange: str, symbol: str) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM watchlist WHERE module = ? AND exchange = ? AND symbol = ?",
                (module.lower(), exchange.lower(), symbol.strip().upper()),
            )
            conn.commit()
            return cur.rowcount

    def list_symbols(self, module: Optional[str] = None, active_only: bool = True) -> List[Dict]:
        query = "SELECT id, module, exchange, symbol, active, added_at FROM watchlist WHERE 1=1"
        params: List = []
        if module:
            query += " AND module = ?"
            params.append(module.lower())
        if active_only:
            query += " AND active = 1"
        query += " ORDER BY id ASC"
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
            return [dict(r) for r in rows]

    def log_sync(
        self,
        module: str,
        exchange: str,
        symbol: str,
        timeframe: str,
        rows_added: int,
        total_rows: int,
        status: str = "OK",
    ) -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sync_logs (module, exchange, symbol, timeframe, rows_added, total_rows, status, synced_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (module.lower(), exchange.lower(), symbol.upper(), timeframe, rows_added, total_rows, status, now),
            )
            conn.commit()

    # --- Trackers (Bước 4) ---
    def add_tracker(
        self,
        config_name: str,
        symbol: str,
        timeframe: str,
        exchange: str = "binance",
        params: Optional[Dict[str, Any]] = None,
        telegram_enabled: bool = True,
        module: str = "spot",
    ) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO trackers (module, config_name, exchange, symbol, timeframe, params_json, telegram_enabled, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    module.lower(),
                    config_name,
                    exchange.lower(),
                    symbol.strip().upper(),
                    timeframe,
                    json.dumps(params or {}),
                    1 if telegram_enabled else 0,
                    now,
                ),
            )
            conn.commit()
            return int(cur.lastrowid)

    def list_trackers(self, module: str = "spot") -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM trackers WHERE module = ? ORDER BY id DESC",
                (module.lower(),),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["params"] = json.loads(d.pop("params_json", "{}") or "{}")
                d["telegram_enabled"] = bool(d["telegram_enabled"])
                out.append(d)
            return out

    def get_tracker(self, tracker_id: int) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM trackers WHERE id = ?", (tracker_id,)).fetchone()
            if not row:
                return None
            d = dict(row)
            d["params"] = json.loads(d.pop("params_json", "{}") or "{}")
            d["telegram_enabled"] = bool(d["telegram_enabled"])
            return d

    def update_tracker(self, tracker_id: int, updates: Dict[str, Any]) -> bool:
        allowed = {"symbol", "timeframe", "exchange", "status", "entry_price", "telegram_enabled", "last_alert_ts", "params_json"}
        sets = []
        vals = []
        for k, v in updates.items():
            if k == "params" and isinstance(v, dict):
                sets.append("params_json = ?")
                vals.append(json.dumps(v, ensure_ascii=False))
            elif k in allowed:
                sets.append(f"{k} = ?")
                if k == "telegram_enabled":
                    vals.append(1 if v else 0)
                else:
                    vals.append(v)
        if not sets:
            return False
        vals.append(tracker_id)
        with self._connect() as conn:
            cur = conn.execute(f"UPDATE trackers SET {', '.join(sets)} WHERE id = ?", vals)
            conn.commit()
            return cur.rowcount > 0

    def delete_tracker(self, tracker_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM trackers WHERE id = ?", (tracker_id,))
            conn.commit()
            return cur.rowcount > 0

    # --- Settings ---
    def set_setting(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO app_settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )
            conn.commit()

    def get_setting(self, key: str, default: str = "") -> str:
        with self._connect() as conn:
            row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
            return str(row["value"]) if row else default

    # --- Saved Presets ---
    def list_presets(self, module: str = "spot") -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM saved_presets WHERE module = ? ORDER BY id DESC",
                (module.lower(),),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["params"] = json.loads(d.pop("params_json", "{}") or "{}")
                out.append(d)
            return out

    def add_preset(
        self,
        name: str,
        symbol: str,
        timeframe: str,
        params: Dict[str, Any],
        exchange: str = "binance",
        roi_pct: float = 0.0,
        mdd_pct: float = 0.0,
        module: str = "spot",
    ) -> int:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO saved_presets (module, name, exchange, symbol, timeframe, params_json, roi_pct, mdd_pct, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    module.lower(),
                    name.strip(),
                    exchange.lower(),
                    symbol.strip().upper(),
                    timeframe,
                    json.dumps(params, ensure_ascii=False),
                    float(roi_pct),
                    float(mdd_pct),
                    now,
                ),
            )
            conn.commit()
            return int(cur.lastrowid)

    def delete_preset(self, preset_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM saved_presets WHERE id = ?", (preset_id,))
            conn.commit()
            return cur.rowcount > 0

    # --- Signal Logs ---
    def add_signal_log(
        self,
        config_name: str,
        symbol: str,
        timeframe: str,
        event_type: str,
        price: Optional[float] = None,
        summary: str = "",
        telegram_sent: bool = False,
        tracker_id: Optional[int] = None,
        module: str = "spot",
    ) -> int:
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO signal_logs (module, tracker_id, config_name, symbol, timeframe, event_type, price, summary, telegram_sent, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    module.lower(),
                    tracker_id,
                    config_name,
                    symbol.upper(),
                    timeframe,
                    event_type,
                    price,
                    summary,
                    1 if telegram_sent else 0,
                    now,
                ),
            )
            conn.commit()
            return int(cur.lastrowid)

    def list_signal_logs(self, module: str = "spot", limit: int = 30) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM signal_logs WHERE module = ? ORDER BY id DESC LIMIT ?",
                (module.lower(), int(limit)),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["telegram_sent"] = bool(d["telegram_sent"])
                out.append(d)
            return out

    # --- Backtest Runs History (Iterative Optimization Log) ---
    def add_backtest_run(
        self,
        exchange: str,
        symbol: str,
        timeframe: str,
        sizing_mode: str,
        cooldown_bars: int,
        best_config_name: str,
        best_roi_pct: float,
        best_mdd_pct: float,
        best_score: float,
        best_pf: float,
        passed_count: int,
        total_tested: int,
        request_payload: Dict[str, Any],
        module: str = "spot",
    ) -> int:
        now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO backtest_runs (
                    module, exchange, symbol, timeframe, sizing_mode, cooldown_bars,
                    best_config_name, best_roi_pct, best_mdd_pct, best_score, best_pf,
                    passed_count, total_tested, request_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    module.lower(),
                    exchange.lower(),
                    symbol.upper(),
                    timeframe,
                    sizing_mode,
                    int(cooldown_bars),
                    best_config_name,
                    float(best_roi_pct),
                    float(best_mdd_pct),
                    float(best_score),
                    float(best_pf),
                    int(passed_count),
                    int(total_tested),
                    json.dumps(request_payload, ensure_ascii=False),
                    now,
                ),
            )
            conn.commit()
            return int(cur.lastrowid)

    def list_backtest_runs(self, module: str = "spot", limit: int = 20) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM backtest_runs WHERE module = ? ORDER BY id DESC LIMIT ?",
                (module.lower(), int(limit)),
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                try:
                    d["request"] = json.loads(d.get("request_json") or "{}")
                except Exception:
                    d["request"] = {}
                out.append(d)
            return out
