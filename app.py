import json
from datetime import datetime, timezone
from pathlib import Path
import time
from typing import Any, Dict, List, Optional
import requests

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from config import BASE_DIR, DATA_DIR
from core.database import DatabaseManager
from core.indicators.registry import compute_indicator, list_indicator_metadata
from core.parquet_store import ParquetCandleStore
from modules.spot.backtester import RuleCondition, SpotBacktester
from modules.spot.data_fetcher import SpotDataFetcher
from modules.spot.excel_exporter import export_backtest_to_excel
from modules.spot.optimizer import SpotOptimizer
from modules.spot.quant_advisor import analyze_and_refine, analyze_top_configs
from modules.spot.telegram_notifier import TelegramNotifier
from modules.vnstock.router import create_vnstock_router


class WatchlistAddReq(BaseModel):
    exchange: str = "binance"
    symbol: str
    sync_now: bool = True
    timeframes: List[str] = ["4h", "1d"]
    lookback_days: int = 365


class SyncReq(BaseModel):
    exchange: str = "binance"
    symbol: str = "BTC/USDT"
    timeframe: str = "4h"
    lookback_days: int = 365
    start_date: Optional[str] = None
    end_date: Optional[str] = None


class BacktestReq(BaseModel):
    exchange: str = "binance"
    symbol: str = "BTC/USDT"
    timeframe: str = "4h"
    initial_capital: float = 10000.0
    sizing_mode: str = "compound_100"
    fixed_order_usd: float = 10000.0
    position_pct: float = 50.0
    max_order_usd: float = 50000.0
    cooldown_bars: int = 0
    fee_pct: float = 0.1
    slippage_pct: float = 0.02
    min_trades: Optional[int] = None
    max_mdd_abs: float = 35.0
    use_walk_forward: bool = True
    combo_mode: str = "all"
    sell_combo_mode: str = "all"
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    param_grid: Optional[Dict[str, Dict[str, Any]]] = None
    buy_specs: Optional[Dict[str, Dict[str, Any]]] = None
    sell_specs: Optional[Dict[str, Dict[str, Any]]] = None


class ExportExcelReq(BaseModel):
    exchange: str = "binance"
    symbol: str = "BTC/USDT"
    top_n: int = 10
    results: Optional[List[Dict[str, Any]]] = None


class TrackerCreateReq(BaseModel):
    config_name: str
    exchange: str = "binance"
    symbol: str
    timeframe: str = "4h"
    params: Dict[str, Any] = {}
    telegram_enabled: bool = True


class TrackerUpdateReq(BaseModel):
    symbol: Optional[str] = None
    timeframe: Optional[str] = None
    status: Optional[str] = None
    telegram_enabled: Optional[bool] = None


class TelegramSettingsReq(BaseModel):
    bot_token: str
    chat_id: str


class SyncAllReq(BaseModel):
    exchange: str = "binance"
    symbol: Optional[str] = None
    timeframes: List[str] = ["1h", "4h", "1d", "1w", "1M"]
    lookback_days: int = 365
    start_date: Optional[str] = None


class PresetCreateReq(BaseModel):
    name: str
    exchange: str = "binance"
    symbol: str
    timeframe: str = "1d"
    params: Dict[str, Any] = {}
    roi_pct: float = 0.0
    mdd_pct: float = 0.0


class TrackerConfirmReq(BaseModel):
    action: str  # confirm_buy | skip | close
    entry_price: Optional[float] = None
    capital: Optional[float] = 10000.0


def create_app(
    db: Optional[DatabaseManager] = None,
    store: Optional[ParquetCandleStore] = None,
    fetcher: Optional[SpotDataFetcher] = None,
) -> FastAPI:
    app = FastAPI(title="MIS Quant Lab — Crypto Spot API", version="1.0.0")
    db_mgr = db or DatabaseManager()
    db_mgr.seed_default_watchlist()
    candle_store = store or ParquetCandleStore()
    if db_mgr.get_setting("parquet_watchlist_reconciled", "") != "1":
        spot_pq_dir = Path(candle_store.base_dir) / "spot"
        if spot_pq_dir.exists():
            for ex_dir in spot_pq_dir.iterdir():
                if not ex_dir.is_dir():
                    continue
                for pf in ex_dir.glob("*.parquet"):
                    parts = pf.stem.rsplit("_", 1)
                    if len(parts) == 2 and "_" in parts[0]:
                        base, quote = parts[0].rsplit("_", 1)
                        try:
                            db_mgr.add_symbol("spot", ex_dir.name, f"{base}/{quote}")
                        except Exception:
                            pass
        db_mgr.set_setting("parquet_watchlist_reconciled", "1")
    spot_fetcher = fetcher or SpotDataFetcher(db=db_mgr, store=candle_store)
    last_backtest_cache: Dict[str, Any] = {"results": [], "request": {}}
    fng_cache: Dict[str, Any] = {"ts": 0.0, "data": None}

    def _fng_label_vi(val: int) -> str:
        if val < 25:
            return "Cực kỳ sợ hãi"
        if val < 46:
            return "Sợ hãi"
        if val <= 55:
            return "Trung tính"
        if val < 75:
            return "Tham lam"
        return "Cực kỳ tham lam"

    def _get_fear_greed() -> Dict[str, Any]:
        now_ts = time.time()
        if fng_cache["data"] is not None and (now_ts - fng_cache["ts"]) < 900:
            return fng_cache["data"]
        try:
            resp = requests.get(
                "https://api.alternative.me/fng/?limit=31",
                headers={"User-Agent": "Mozilla/5.0 (compatible; MISQuantLab/1.0)"},
                timeout=2.5,
            )
            payload = resp.json().get("data", [])
            if payload:
                cur_val = int(payload[0]["value"])
                yest_val = int(payload[1]["value"]) if len(payload) > 1 else cur_val
                week_val = int(payload[7]["value"]) if len(payload) > 7 else int(payload[-1]["value"])
                month_val = int(payload[30]["value"]) if len(payload) > 30 else int(payload[-1]["value"])
                out = {
                    "available": True,
                    "value": cur_val,
                    "classification_vi": _fng_label_vi(cur_val),
                    "yesterday": yest_val,
                    "last_week": week_val,
                    "last_month": month_val,
                    "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                }
                fng_cache["ts"] = now_ts
                fng_cache["data"] = out
                return out
        except Exception:
            pass
        return fng_cache["data"] or {
            "available": False,
            "value": None,
            "classification_vi": "Chưa có mạng",
            "yesterday": None,
            "last_week": None,
            "last_month": None,
            "updated_at": "",
        }

    def _compute_halving_phase() -> Dict[str, Any]:
        # Chu kỳ 4 bắt đầu từ Halving 2024-04-20
        halving4 = datetime(2024, 4, 20, tzinfo=timezone.utc)
        now_dt = datetime.now(timezone.utc)
        months = max(0, (now_dt.year - halving4.year) * 12 + (now_dt.month - halving4.month))
        if months < 18:
            phase = "Pha 1: Tăng trưởng (0–18T)"
        elif months < 30:
            phase = "Pha 2: Downtrend (18–30T)"
        elif months < 42:
            phase = "Pha 3: Tích lũy đáy (30–42T)"
        else:
            phase = "Pha 4: Tiền Halving (42–48T)"
        return {"cycle": "CK4 (2024–2028)", "months_since_halving": months, "phase": phase}

    def _eval_tracker_live(item: Dict[str, Any]) -> Dict[str, Any]:
        df = candle_store.load_ohlcv("spot", item["exchange"], item["symbol"], item["timeframe"])
        params = item.get("params") or {}
        buy_cfg = params.get("buy") or {}
        sell_cfg = params.get("sell") or {}
        user_pos = params.get("user_position") or {"state": "none", "entry_price": None, "capital": 10000.0}
        backtest_ref = params.get("backtest_ref") or {}

        if df.empty or len(df) < 3:
            return {
                "has_data": False,
                "signal_state": "CHƯA CÓ NẾN",
                "met_count": 0,
                "total_conds": 0,
                "checklist": [],
                "closed_time": "",
                "closed_price": None,
                "user_position": user_pos,
                "backtest_ref": backtest_ref,
                "sl_price": None,
                "sl_dist_pct": None,
            }

        idx = -2 if len(df) >= 2 else -1
        c_row = df.iloc[idx]
        c_price = float(c_row["close"])
        c_time = str(c_row["datetime_vn"])
        cur_price = float(df["close"].iloc[-1])

        rsi_s = compute_indicator(df, "RSI", {"period": 14})
        mfi_s = compute_indicator(df, "MFI", {"period": 14})
        rsi_v = float(rsi_s.iloc[idx])
        mfi_v = float(mfi_s.iloc[idx])

        checks = []

        # 1. Price vs EMA dài hạn (hỗ trợ 'buy_price_vs_ema', 'buy_price_ema' và legacy 'price_vs_ema'/'ema_period')
        raw_p_ema = buy_cfg.get("buy_price_vs_ema") if buy_cfg.get("buy_price_vs_ema") is not None else buy_cfg.get("buy_price_ema")
        if raw_p_ema is not None or "price_vs_ema" in buy_cfg or "ema_period" in buy_cfg:
            ema_p = int(raw_p_ema or buy_cfg.get("ema_period") or 200)
            ema_s = compute_indicator(df, "EMA", {"period": ema_p})
            ema_v = float(ema_s.iloc[idx])
            cfg_nm = str(tracker.get("config_name") or "")
            mode = buy_cfg.get("buy_price_vs_ema_dir") or buy_cfg.get("price_vs_ema")
            if not mode:
                mode = "above" if ("Giá>EMA" in cfg_nm or "Giá > EMA" in cfg_nm) else "below"
            ok = (c_price < ema_v) if mode == "below" else (c_price > ema_v)
            diff_pct = (c_price / ema_v - 1.0) * 100.0 if ema_v else 0.0
            checks.append({
                "label": f"Giá {'<' if mode == 'below' else '>'} EMA({ema_p})",
                "ok": bool(ok),
                "detail": f"${c_price:,.2f} vs ${ema_v:,.2f} ({diff_pct:+.1f}%)",
            })

        # 2. EMA Cross Buy ('buy_ema_cross' hoặc legacy 'ema_cross')
        if buy_cfg.get("buy_ema_cross") or "ema_cross" in buy_cfg or ("ema_fast" in buy_cfg and "ema_slow" in buy_cfg):
            pair = buy_cfg.get("buy_ema_cross")
            ef_p = int(pair[0]) if isinstance(pair, (list, tuple)) and len(pair) == 2 else int(buy_cfg.get("ema_fast", 20) or 20)
            es_p = int(pair[1]) if isinstance(pair, (list, tuple)) and len(pair) == 2 else int(buy_cfg.get("ema_slow", 50) or 50)
            ef_s = compute_indicator(df, "EMA", {"period": ef_p})
            es_s = compute_indicator(df, "EMA", {"period": es_p})
            ef_v, es_v = float(ef_s.iloc[idx]), float(es_s.iloc[idx])
            checks.append({
                "label": f"EMA({ef_p}) > EMA({es_p})",
                "ok": bool(ef_v > es_v),
                "detail": f"${ef_v:,.2f} vs ${es_v:,.2f}",
            })

        # 3. RSI < ngưỡng ('buy_rsi' hoặc legacy 'rsi_lt')
        if buy_cfg.get("buy_rsi") is not None or "rsi_lt" in buy_cfg:
            thr = float(buy_cfg.get("buy_rsi") if buy_cfg.get("buy_rsi") is not None else buy_cfg["rsi_lt"])
            checks.append({"label": f"RSI(14) < {thr:g}", "ok": bool(rsi_v < thr), "detail": f"Hiện tại: {rsi_v:.1f}"})

        # 4. RSI Phân kỳ Dương ('buy_rsi_div')
        if buy_cfg.get("buy_rsi_div") is not None:
            lb = int(buy_cfg["buy_rsi_div"])
            div_s = compute_indicator(df, "RSI_BULL_DIV", {"period": 14, "lookback": lb})
            div_v = float(div_s.iloc[idx])
            checks.append({
                "label": f"RSI(14) Phân kỳ Dương ({lb} nến)",
                "ok": bool(div_v > 0.5),
                "detail": "Đã xuất hiện đáy phân kỳ" if div_v > 0.5 else f"Chưa thấy trong {lb} nến",
            })

        # 5. MFI < ngưỡng ('buy_mfi' hoặc legacy 'mfi_lt')
        if buy_cfg.get("buy_mfi") is not None or "mfi_lt" in buy_cfg:
            thr = float(buy_cfg.get("buy_mfi") if buy_cfg.get("buy_mfi") is not None else buy_cfg["mfi_lt"])
            checks.append({"label": f"MFI(14) < {thr:g}", "ok": bool(mfi_v < thr), "detail": f"Hiện tại: {mfi_v:.1f}"})

        # 6. MACD Hist > ngưỡng ('buy_macd')
        if buy_cfg.get("buy_macd") is not None:
            thr = float(buy_cfg["buy_macd"])
            macd_s = compute_indicator(df, "MACD_HIST", {"fast": 12, "slow": 26, "signal": 9})
            mv = float(macd_s.iloc[idx])
            checks.append({"label": f"MACD Hist > {thr:g}", "ok": bool(mv > thr), "detail": f"Hiện tại: {mv:.4f}"})

        # 7. Bollinger %B < ngưỡng ('buy_bb')
        if buy_cfg.get("buy_bb") is not None:
            thr = float(buy_cfg["buy_bb"])
            bb_s = compute_indicator(df, "BB_PCT", {"period": 20, "std": 2.0})
            bv = float(bb_s.iloc[idx])
            checks.append({"label": f"BB %B < {thr:g}", "ok": bool(bv < thr), "detail": f"Hiện tại: {bv:.2f}"})

        # 8. Volume spike ('buy_vol')
        if buy_cfg.get("buy_vol") is not None:
            thr = float(buy_cfg["buy_vol"])
            vol_s = compute_indicator(df, "VOL_MULT", {"period": 20})
            vv = float(vol_s.iloc[idx])
            checks.append({"label": f"Vol > {thr:g}x MA20", "ok": bool(vv > thr), "detail": f"Hiện tại: {vv:.2f}x"})

        if not checks:
            checks.append({
                "label": "RSI(14) tham chiếu",
                "ok": bool(rsi_v < 35),
                "detail": f"RSI: {rsi_v:.1f} • MFI: {mfi_v:.1f}",
            })

        met = sum(1 for ch in checks if ch["ok"])
        tot = len(checks)
        if met == tot and tot > 0:
            sig_state = "TÍN HIỆU MUA"
        elif met >= max(1, tot - 1) and tot > 1:
            sig_state = "SẮP ĐẠT"
        else:
            sig_state = "CHỜ MUA"

        # Kiểm tra thoát lệnh đầy đủ nếu user đang mở vị thế thực tế
        sl_price = None
        sl_dist_pct = None
        if user_pos.get("state") == "open" and user_pos.get("entry_price"):
            ep = float(user_pos["entry_price"])
            sell_hit = False

            # Stop Loss cố định
            raw_sl = sell_cfg.get("sell_stop_loss") if sell_cfg.get("sell_stop_loss") is not None else sell_cfg.get("stop_loss_pct")
            if raw_sl is not None:
                sl_pct = abs(float(raw_sl))
                sl_price = round(ep * (1.0 - sl_pct / 100.0), 4)
                sl_dist_pct = round((cur_price / sl_price - 1.0) * 100.0, 2) if sl_price > 0 else None
                if cur_price <= sl_price:
                    sell_hit = True

            # Trailing Stop % từ đỉnh (tính từ entry_time nếu có, hoặc đỉnh từ entry_price)
            tp_plan = sell_cfg.get("sell_tp_plan") or {}
            trail_pct = sell_cfg.get("sell_trailing_pct")
            if tp_plan and tp_plan.get("tp3_trail_pct"):
                trail_pct = max(float(trail_pct or 0.0), float(tp_plan["tp3_trail_pct"]))
            if trail_pct:
                t_pct = abs(float(trail_pct))
                entry_dt = str(user_pos.get("entry_time") or "")
                sub_df = df[df["datetime_vn"] >= entry_dt] if entry_dt else df.tail(30)
                peak_p = max(ep, float(sub_df["high"].max()) if not sub_df.empty else cur_price)
                trail_stop_p = round(peak_p * (1.0 - t_pct / 100.0), 4)
                if sl_price is None or trail_stop_p > sl_price:
                    sl_price = trail_stop_p
                    sl_dist_pct = round((cur_price / sl_price - 1.0) * 100.0, 2) if sl_price > 0 else None
                if cur_price <= trail_stop_p:
                    sell_hit = True

            # TP nhiều mốc hoặc Take Profit cố định
            if tp_plan and tp_plan.get("tp1_pct"):
                tp1_p = ep * (1.0 + float(tp_plan["tp1_pct"]) / 100.0)
                if cur_price >= tp1_p:
                    sell_hit = True
            if sell_cfg.get("sell_take_profit") is not None:
                tp_p = ep * (1.0 + float(sell_cfg["sell_take_profit"]) / 100.0)
                if cur_price >= tp_p:
                    sell_hit = True

            # Chỉ báo bán kỹ thuật
            rsi_gt_thr = sell_cfg.get("sell_rsi_gt") if sell_cfg.get("sell_rsi_gt") is not None else sell_cfg.get("rsi_gt")
            if rsi_gt_thr is not None and rsi_v > float(rsi_gt_thr):
                sell_hit = True
            if sell_cfg.get("sell_ema_cross") or "ema_cross_below" in sell_cfg or ("ema_fast" in sell_cfg and "ema_slow" in sell_cfg):
                spair = sell_cfg.get("sell_ema_cross")
                sef_p = int(spair[0]) if isinstance(spair, (list, tuple)) and len(spair) == 2 else int(sell_cfg.get("ema_fast", 20) or 20)
                ses_p = int(spair[1]) if isinstance(spair, (list, tuple)) and len(spair) == 2 else int(sell_cfg.get("ema_slow", 50) or 50)
                sef_s = compute_indicator(df, "EMA", {"period": sef_p})
                ses_s = compute_indicator(df, "EMA", {"period": ses_p})
                if len(sef_s) >= 3 and float(sef_s.iloc[idx - 1]) >= float(ses_s.iloc[idx - 1]) and float(sef_s.iloc[idx]) < float(ses_s.iloc[idx]):
                    sell_hit = True
            if sell_cfg.get("sell_macd_lt") is not None:
                macd_s = compute_indicator(df, "MACD_HIST", {"fast": 12, "slow": 26, "signal": 9})
                if float(macd_s.iloc[idx]) < float(sell_cfg["sell_macd_lt"]):
                    sell_hit = True
            if sell_cfg.get("sell_bb_gt") is not None:
                bb_s = compute_indicator(df, "BB_PCT", {"period": 20, "std": 2.0})
                if float(bb_s.iloc[idx]) > float(sell_cfg["sell_bb_gt"]):
                    sell_hit = True
            if sell_cfg.get("sell_rsi_div") is not None:
                slb = int(sell_cfg["sell_rsi_div"])
                sdiv_s = compute_indicator(df, "RSI_BEAR_DIV", {"period": 14, "lookback": slb})
                if float(sdiv_s.iloc[idx]) > 0.5:
                    sell_hit = True

            sig_state = "TÍN HIỆU BÁN" if sell_hit else "ĐANG GIỮ"

        return {
            "has_data": True,
            "signal_state": sig_state,
            "met_count": met,
            "total_conds": tot,
            "checklist": checks,
            "closed_time": c_time,
            "closed_price": round(c_price, 4),
            "current_price": round(cur_price, 4),
            "rsi_14": round(rsi_v, 2),
            "mfi_14": round(mfi_v, 2),
            "user_position": user_pos,
            "backtest_ref": backtest_ref,
            "sl_price": sl_price,
            "sl_dist_pct": sl_dist_pct,
        }

    @app.get("/", response_class=HTMLResponse)
    def serve_ui():
        index_path = BASE_DIR / "web" / "index.html"
        if not index_path.exists():
            return HTMLResponse("<h1>Chưa tìm thấy giao diện web/index.html</h1>", status_code=404)
        return HTMLResponse(index_path.read_text(encoding="utf-8"), headers={"Cache-Control": "no-store, no-cache, must-revalidate", "Pragma": "no-cache"})

    @app.get("/api/spot/indicators")
    def get_indicators():
        return {"indicators": list_indicator_metadata()}

    @app.get("/api/spot/overview")
    def get_overview():
        symbols = db_mgr.list_symbols("spot")
        radar = []
        btc_1d_df = None
        for item in symbols:
            df_4h = candle_store.load_ohlcv("spot", item["exchange"], item["symbol"], "4h")
            df_1d = candle_store.load_ohlcv("spot", item["exchange"], item["symbol"], "1d")
            df_1w = candle_store.load_ohlcv("spot", item["exchange"], item["symbol"], "1w")
            df_1h = candle_store.load_ohlcv("spot", item["exchange"], item["symbol"], "1h")
            if item["symbol"].upper() == "BTC/USDT" and not df_1d.empty:
                btc_1d_df = df_1d

            df = df_4h if not df_4h.empty else df_1d
            ind_1d = None
            if not df_1d.empty and len(df_1d) >= 20:
                idx_c = -2 if len(df_1d) >= 2 else -1
                c1d = float(df_1d["close"].iloc[idx_c])
                r14 = float(compute_indicator(df_1d, "RSI", {"period": 14}).iloc[idx_c])
                m14 = float(compute_indicator(df_1d, "MFI", {"period": 14}).iloc[idx_c])
                e200 = float(compute_indicator(df_1d, "EMA", {"period": 200}).iloc[idx_c])
                vs_e200 = round((c1d / e200 - 1.0) * 100.0, 1) if e200 > 0 else 0.0
                ind_1d = {
                    "rsi_14": round(r14, 1),
                    "mfi_14": round(m14, 1),
                    "ema_200": round(e200, 2),
                    "vs_ema200_pct": vs_e200,
                }

            tf_summary = {
                "1h": len(df_1h),
                "4h": len(df_4h),
                "1d": len(df_1d),
                "1w": len(df_1w),
                "first_1d": str(df_1d["datetime_vn"].iloc[0])[:10] if not df_1d.empty else None,
            }

            if not df.empty and len(df) >= 2:
                last_close = float(df["close"].iloc[-1])
                prev_idx = max(0, len(df) - 7)
                prev_close = float(df["close"].iloc[prev_idx])
                chg_pct = round((last_close / prev_close - 1.0) * 100.0, 2) if prev_close > 0 else 0.0
                radar.append(
                    {
                        "exchange": item["exchange"],
                        "symbol": item["symbol"],
                        "price": round(last_close, 4),
                        "change_24h_pct": chg_pct,
                        "rows_cached": len(df),
                        "last_time_vn": str(df["datetime_vn"].iloc[-1]),
                        "ind_1d": ind_1d,
                        "tf_summary": tf_summary,
                    }
                )
            else:
                radar.append(
                    {
                        "exchange": item["exchange"],
                        "symbol": item["symbol"],
                        "price": None,
                        "change_24h_pct": 0.0,
                        "rows_cached": 0,
                        "last_time_vn": "Chưa tải dữ liệu",
                        "ind_1d": ind_1d,
                        "tf_summary": tf_summary,
                    }
                )

        halving = _compute_halving_phase()
        btc_ctx: Dict[str, Any] = {
            **halving,
            "price": None,
            "ath": None,
            "from_ath_pct": None,
            "rsi_14": None,
            "mfi_14": None,
            "vs_ema200_pct": None,
            "first_date": None,
        }
        if btc_1d_df is not None and not btc_1d_df.empty:
            cur_p = float(btc_1d_df["close"].iloc[-1])
            ath_p = float(btc_1d_df["high"].max())
            idx_c = -2 if len(btc_1d_df) >= 2 else -1
            c_cl = float(btc_1d_df["close"].iloc[idx_c])
            r14 = float(compute_indicator(btc_1d_df, "RSI", {"period": 14}).iloc[idx_c])
            m14 = float(compute_indicator(btc_1d_df, "MFI", {"period": 14}).iloc[idx_c])
            e200 = float(compute_indicator(btc_1d_df, "EMA", {"period": 200}).iloc[idx_c])
            btc_ctx.update({
                "price": round(cur_p, 2),
                "ath": round(ath_p, 2),
                "from_ath_pct": round((cur_p / ath_p - 1.0) * 100.0, 1) if ath_p > 0 else None,
                "rsi_14": round(r14, 1),
                "mfi_14": round(m14, 1),
                "vs_ema200_pct": round((c_cl / e200 - 1.0) * 100.0, 1) if e200 > 0 else None,
                "first_date": str(btc_1d_df["datetime_vn"].iloc[0])[:10],
            })

        trackers = db_mgr.list_trackers("spot")
        tracker_previews = []
        open_cnt = 0
        near_cnt = 0
        for t in trackers:
            ev = _eval_tracker_live(t)
            if ev["signal_state"] in ("ĐANG GIỮ", "TÍN HIỆU BÁN"):
                open_cnt += 1
            if ev["signal_state"] in ("SẮP ĐẠT", "TÍN HIỆU MUA"):
                near_cnt += 1
            if len(tracker_previews) < 3:
                tracker_previews.append({
                    "id": t["id"],
                    "config_name": t["config_name"],
                    "symbol": t["symbol"],
                    "timeframe": t["timeframe"],
                    "signal_state": ev["signal_state"],
                    "met_count": ev["met_count"],
                    "total_conds": ev["total_conds"],
                    "current_price": ev.get("current_price"),
                })

        return {
            "radar": radar,
            "tracker_count": len(trackers),
            "btc_context": btc_ctx,
            "fear_greed": _get_fear_greed(),
            "tracker_summary": {
                "total": len(trackers),
                "open_count": open_cnt,
                "near_count": near_cnt,
                "previews": tracker_previews,
            },
        }

    @app.get("/api/spot/watchlist")
    def list_watchlist():
        return {"items": db_mgr.list_symbols("spot")}

    @app.post("/api/spot/watchlist")
    def add_watchlist(req: WatchlistAddReq):
        try:
            db_mgr.add_symbol("spot", req.exchange, req.symbol)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        sync_results = []
        if req.sync_now:
            for tf in req.timeframes:
                try:
                    sync_results.append(spot_fetcher.sync_symbol(req.exchange, req.symbol.upper(), tf, req.lookback_days))
                except Exception as exc:
                    sync_results.append({"timeframe": tf, "error": str(exc)})
        return {"ok": True, "symbol": req.symbol.upper(), "sync_results": sync_results}

    @app.delete("/api/spot/watchlist")
    def delete_watchlist(exchange: str, symbol: str):
        removed = db_mgr.remove_symbol("spot", exchange, symbol)
        return {"ok": removed > 0, "removed": removed}

    @app.get("/api/spot/data-range")
    def get_data_range(exchange: str = "binance", symbol: str = "BTC/USDT", timeframe: str = "4h"):
        df = candle_store.load_ohlcv("spot", exchange, symbol.upper(), timeframe)
        if df.empty:
            return {"rows": 0, "first_vn": None, "last_vn": None}
        return {
            "rows": len(df),
            "first_vn": str(df["datetime_vn"].iloc[0]),
            "last_vn": str(df["datetime_vn"].iloc[-1]),
        }

    @app.post("/api/spot/sync")
    def sync_candles(req: SyncReq):
        try:
            res = spot_fetcher.sync_symbol(
                req.exchange,
                req.symbol.upper(),
                req.timeframe,
                req.lookback_days,
                start_date=req.start_date,
                end_date=req.end_date,
            )
            return res
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/spot/sync-all")
    def sync_all_candles(req: SyncAllReq):
        tfs = req.timeframes or ["1h", "4h", "1d", "1w", "1M"]
        targets = (
            [{"exchange": req.exchange, "symbol": req.symbol.upper()}]
            if req.symbol
            else db_mgr.list_symbols("spot")
        )
        synced = []
        for tgt in targets:
            for tf in tfs:
                try:
                    res = spot_fetcher.sync_symbol(
                        tgt["exchange"],
                        tgt["symbol"],
                        tf,
                        req.lookback_days,
                        start_date=req.start_date,
                    )
                    synced.append({"symbol": tgt["symbol"], "timeframe": tf, "total_rows": res["total_rows"], "rows_added": res["rows_added"]})
                except Exception as exc:
                    synced.append({"symbol": tgt["symbol"], "timeframe": tf, "error": str(exc)})
        return {"ok": True, "count": len(synced), "results": synced}

    @app.get("/api/spot/presets")
    def list_saved_presets():
        return {"presets": db_mgr.list_presets("spot")}

    @app.post("/api/spot/presets")
    def create_saved_preset(req: PresetCreateReq):
        pid = db_mgr.add_preset(
            name=req.name,
            symbol=req.symbol,
            timeframe=req.timeframe,
            params=req.params,
            exchange=req.exchange,
            roi_pct=req.roi_pct,
            mdd_pct=req.mdd_pct,
        )
        return {"ok": True, "id": pid}

    @app.delete("/api/spot/presets/{preset_id}")
    def delete_saved_preset(preset_id: int):
        ok = db_mgr.delete_preset(preset_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Không tìm thấy preset.")
        return {"ok": True}

    @app.post("/api/spot/backtest")
    def run_backtest(req: BacktestReq):
        df = candle_store.load_ohlcv("spot", req.exchange, req.symbol.upper(), req.timeframe)
        if df.empty:
            raise HTTPException(
                status_code=404,
                detail=f"Chưa có dữ liệu cục bộ cho {req.symbol} ({req.timeframe}). Hãy bấm 'Tải / Cập nhật Nến' trước.",
            )
        if req.start_date:
            df = df[df["datetime_vn"] >= f"{req.start_date.strip()} 00:00:00"]
        if req.end_date:
            df = df[df["datetime_vn"] <= f"{req.end_date.strip()} 23:59:59"]
        df = df.reset_index(drop=True)
        if len(df) < 30:
            raise HTTPException(
                status_code=400,
                detail=f"Trong khoảng {req.start_date or '...'} → {req.end_date or '...'} chỉ có {len(df)} nến (cần tối thiểu 30 nến). Hãy bấm 'Tải / Cập nhật Nến' theo khoảng ngày đã chọn.",
            )
        bt = SpotBacktester(
            initial_capital=req.initial_capital,
            fee_pct=req.fee_pct,
            slippage_pct=req.slippage_pct,
            sizing_mode=req.sizing_mode,
            fixed_order_usd=req.fixed_order_usd,
            position_pct=req.position_pct,
            max_order_usd=req.max_order_usd,
        )
        opt = SpotOptimizer(bt)
        out = opt.run_grid_or_manual(
            df=df,
            timeframe=req.timeframe,
            param_grid=req.param_grid,
            min_trades=req.min_trades,
            max_mdd_abs=req.max_mdd_abs,
            use_walk_forward=req.use_walk_forward,
            combo_mode=req.combo_mode,
            sell_combo_mode=req.sell_combo_mode,
            buy_specs=req.buy_specs,
            sell_specs=req.sell_specs,
            cooldown_bars=req.cooldown_bars,
        )
        last_backtest_cache["results"] = out["results"]
        req_dict = req.model_dump()
        last_backtest_cache["request"] = req_dict
        top0 = out["results"][0] if out["results"] else {}
        try:
            run_id = db_mgr.add_backtest_run(
                exchange=req.exchange,
                symbol=req.symbol,
                timeframe=req.timeframe,
                sizing_mode=req.sizing_mode,
                cooldown_bars=req.cooldown_bars,
                best_config_name=str(top0.get("config_name") or "(Chưa có cấu hình đạt chuẩn)"),
                best_roi_pct=float(top0.get("roi_pct") or 0.0),
                best_mdd_pct=float(top0.get("mdd_pct") or 0.0),
                best_score=float(top0.get("score") or 0.0),
                best_pf=float(top0.get("profit_factor") or 0.0),
                passed_count=int(out.get("passed_count") or 0),
                total_tested=int(out.get("total_tested") or 0),
                request_payload=req_dict,
            )
            out["run_id"] = run_id
        except Exception:
            pass
        return out

    @app.get("/api/spot/backtest-runs")
    def list_backtest_runs():
        return {"runs": db_mgr.list_backtest_runs("spot", limit=20)}

    @app.post("/api/spot/analyze-and-refine")
    def analyze_backtest_and_refine(payload: Dict[str, Any]):
        target_res = payload.get("result")
        if target_res is None:
            idx = int(payload.get("result_index") or 0)
            results = last_backtest_cache.get("results") or []
            if not results or idx < 0 or idx >= len(results):
                raise HTTPException(status_code=400, detail="Chưa có kết quả backtest để phân tích.")
            target_res = results[idx]
        req_payload = (
            payload.get("current_request")
            or payload.get("request_payload")
            or last_backtest_cache.get("request")
            or {}
        )
        return analyze_and_refine(target_res, req_payload)

    @app.post("/api/spot/analyze-top10")
    def analyze_top10_configs(payload: Dict[str, Any]):
        results = payload.get("results") or last_backtest_cache.get("results") or []
        if not results:
            raise HTTPException(status_code=400, detail="Chưa có danh sách Top cấu hình từ Màn 2 để phân tích.")
        req_payload = (
            payload.get("current_request")
            or payload.get("request_payload")
            or last_backtest_cache.get("request")
            or {}
        )
        anchor_idx = payload.get("anchor_index")
        if anchor_idx is not None:
            anchor_idx = int(anchor_idx)
        return analyze_top_configs(results[:10], req_payload, anchor_index=anchor_idx)

    @app.post("/api/spot/export-excel")
    def export_excel(req: ExportExcelReq):
        results = req.results if req.results else last_backtest_cache.get("results", [])
        if not results:
            raise HTTPException(status_code=400, detail="Chưa có kết quả backtest nào để xuất Excel.")
        export_dir = DATA_DIR / "exports"
        safe_sym = req.symbol.replace("/", "_")
        out_path = export_dir / f"MIS_Spot_{safe_sym}_Top{req.top_n}.xlsx"
        export_backtest_to_excel(results, out_path, exchange=req.exchange, symbol=req.symbol, top_n=req.top_n)
        return FileResponse(
            path=out_path,
            filename=out_path.name,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    @app.get("/api/spot/chart-data")
    def get_chart_data(
        exchange: str = "binance",
        symbol: str = "BTC/USDT",
        timeframe: str = "4h",
        ema_fast: int = 20,
        ema_slow: int = 50,
        ema_long: int = 200,
        rsi_buy: float = 35.0,
        limit: int = 1500,
    ):
        df = candle_store.load_ohlcv("spot", exchange, symbol.upper(), timeframe)
        if df.empty:
            raise HTTPException(status_code=404, detail=f"Chưa có dữ liệu nến {symbol} ({timeframe}).")

        tail_df = df.tail(limit).reset_index(drop=True)
        ema_f_s = compute_indicator(df, "EMA", {"period": ema_fast})
        ema_s_s = compute_indicator(df, "EMA", {"period": ema_slow})
        ema_l_s = compute_indicator(df, "EMA", {"period": ema_long})
        ema_20_s = compute_indicator(df, "EMA", {"period": 20})
        ema_50_s = compute_indicator(df, "EMA", {"period": 50})
        ema_70_s = compute_indicator(df, "EMA", {"period": 70})
        ema_200_s = compute_indicator(df, "EMA", {"period": 200})
        rsi_s = compute_indicator(df, "RSI", {"period": 14})
        mfi_s = compute_indicator(df, "MFI", {"period": 14})
        macd_s = compute_indicator(df, "MACD_HIST", {"fast": 12, "slow": 26, "signal": 9})
        bb_s = compute_indicator(df, "BB_PCT", {"period": 20, "std": 2.0})
        vol_s = compute_indicator(df, "VOL_RATIO", {"period": 20})
        div_s = compute_indicator(df, "RSI_BULL_DIV", {"period": 14, "lookback": 30})

        ema_f = ema_f_s.tail(limit).round(4).tolist()
        ema_s = ema_s_s.tail(limit).round(4).tolist()
        ema_l = ema_l_s.tail(limit).round(4).tolist()
        rsi = rsi_s.tail(limit).round(2).tolist()
        mfi = mfi_s.tail(limit).round(2).tolist()

        idx_closed = -2 if len(df) >= 2 else -1
        latest_indicators = {
            "time_vn": str(df["datetime_vn"].iloc[idx_closed]),
            "close": round(float(df["close"].iloc[idx_closed]), 4),
            "ema_fast_period": ema_fast,
            "ema_slow_period": ema_slow,
            "ema_long_period": ema_long,
            "ema_fast": round(float(ema_f_s.iloc[idx_closed]), 4),
            "ema_slow": round(float(ema_s_s.iloc[idx_closed]), 4),
            "ema_long": round(float(ema_l_s.iloc[idx_closed]), 4),
            "ema_20": round(float(ema_20_s.iloc[idx_closed]), 4),
            "ema_50": round(float(ema_50_s.iloc[idx_closed]), 4),
            "ema_70": round(float(ema_70_s.iloc[idx_closed]), 4),
            "ema_200": round(float(ema_200_s.iloc[idx_closed]), 4),
            "rsi_14": round(float(rsi_s.iloc[idx_closed]), 2),
            "mfi_14": round(float(mfi_s.iloc[idx_closed]), 2),
            "macd_hist": round(float(macd_s.iloc[idx_closed]), 4),
            "bb_pct": round(float(bb_s.iloc[idx_closed]), 4),
            "vol_ratio": round(float(vol_s.iloc[idx_closed]), 2),
            "rsi_bull_div": float(div_s.iloc[idx_closed]),
        }

        bt = SpotBacktester()
        buy_conds = [
            RuleCondition("BUY", "EMA", "ema_gt", {"period": ema_fast}, compare_params={"period": ema_slow}, label=f"EMA({ema_fast}) > EMA({ema_slow})"),
            RuleCondition("BUY", "RSI", "lt", {"period": 14}, threshold=rsi_buy, label=f"RSI(14) < {rsi_buy}"),
        ]
        signal_status = bt.inspect_current_signal(df, buy_conds)

        candles = [
            {
                "time": str(r["datetime_vn"]),
                "open": float(r["open"]),
                "high": float(r["high"]),
                "low": float(r["low"]),
                "close": float(r["close"]),
                "volume": float(r["volume"]),
            }
            for _, r in tail_df.iterrows()
        ]
        return {
            "symbol": symbol.upper(),
            "timeframe": timeframe,
            "candles": candles,
            "ema_fast": ema_f,
            "ema_slow": ema_s,
            "ema_long": ema_l,
            "rsi": rsi,
            "mfi": mfi,
            "latest_indicators": latest_indicators,
            "signal_status": signal_status,
        }

    # --- Trackers CRUD (Bước 4) ---
    @app.get("/api/spot/trackers")
    def get_trackers():
        items = db_mgr.list_trackers("spot")
        for item in items:
            ev = _eval_tracker_live(item)
            item["current_price"] = ev.get("current_price")
            item["live_eval"] = ev
        return {"trackers": items}

    @app.post("/api/spot/trackers/scan")
    def scan_trackers():
        items = db_mgr.list_trackers("spot")
        token = db_mgr.get_setting("telegram_bot_token", "")
        chat_id = db_mgr.get_setting("telegram_chat_id", "")
        notifier = TelegramNotifier(token, chat_id)
        seen_pairs = set()
        for t in items:
            pair = (t["exchange"], t["symbol"], t["timeframe"])
            if pair not in seen_pairs:
                seen_pairs.add(pair)
                try:
                    spot_fetcher.sync_symbol(t["exchange"], t["symbol"], t["timeframe"], 365)
                except Exception:
                    pass
        updated = []
        alerts_sent = 0
        for t in db_mgr.list_trackers("spot"):
            ev = _eval_tracker_live(t)
            st = ev["signal_state"]
            sent = False
            if st in ("TÍN HIỆU MUA", "TÍN HIỆU BÁN", "SẮP ĐẠT") and t.get("telegram_enabled") and notifier.is_configured():
                msg = (
                    f"<b>MIS Quant Lab — {st}</b>\n"
                    f"• Cấu hình: {t['config_name']}\n"
                    f"• Cặp: {t['symbol']} ({t['timeframe']})\n"
                    f"• Giá đóng nến: ${ev.get('closed_price')} • Tiến độ: {ev['met_count']}/{ev['total_conds']}"
                )
                res = notifier.send_message(msg)
                sent = bool(res.get("ok"))
                if sent:
                    alerts_sent += 1
            db_mgr.add_signal_log(
                tracker_id=t["id"],
                config_name=t["config_name"],
                symbol=t["symbol"],
                timeframe=t["timeframe"],
                event_type=st,
                price=ev.get("closed_price"),
                summary=f"Đạt {ev['met_count']}/{ev['total_conds']} điều kiện • RSI {ev.get('rsi_14')}",
                telegram_sent=sent,
            )
            t["live_eval"] = ev
            updated.append(t)
        return {"ok": True, "scanned": len(updated), "alerts_sent": alerts_sent, "trackers": updated}

    @app.post("/api/spot/trackers/{tracker_id}/confirm")
    def confirm_tracker_position(tracker_id: int, req: TrackerConfirmReq):
        t = db_mgr.get_tracker(tracker_id)
        if not t:
            raise HTTPException(status_code=404, detail="Không tìm thấy cấu hình theo dõi.")
        params = dict(t.get("params") or {})
        if req.action == "confirm_buy":
            params["user_position"] = {
                "state": "open",
                "entry_price": req.entry_price,
                "capital": req.capital or 10000.0,
                "confirmed_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
            }
            new_status = f"Đang giữ @ ${req.entry_price:,.2f}" if req.entry_price else "Đang giữ vị thế"
            ev_type = "KHỚP MUA THỰC TẾ"
        elif req.action == "close":
            params["user_position"] = {"state": "none", "entry_price": None, "capital": req.capital or 10000.0}
            new_status = "Đang chờ tín hiệu Mua"
            ev_type = "ĐÓNG VỊ THẾ"
        else:
            params["user_position"] = {"state": "skipped", "entry_price": None, "capital": req.capital or 10000.0}
            new_status = "Đã bỏ qua tín hiệu gần nhất"
            ev_type = "BỎ QUA TÍN HIỆU"

        db_mgr.update_tracker(tracker_id, {"params": params, "status": new_status, "entry_price": req.entry_price})
        db_mgr.add_signal_log(
            tracker_id=tracker_id,
            config_name=t["config_name"],
            symbol=t["symbol"],
            timeframe=t["timeframe"],
            event_type=ev_type,
            price=req.entry_price,
            summary=f"Vốn phân bổ: ${req.capital or 10000:,.0f}",
            telegram_sent=False,
        )
        return {"ok": True}

    @app.get("/api/spot/signal-logs")
    def get_signal_logs():
        return {"logs": db_mgr.list_signal_logs("spot", limit=30)}

    @app.post("/api/spot/trackers")
    def create_tracker(req: TrackerCreateReq):
        tid = db_mgr.add_tracker(
            config_name=req.config_name,
            symbol=req.symbol,
            timeframe=req.timeframe,
            exchange=req.exchange,
            params=req.params,
            telegram_enabled=req.telegram_enabled,
        )
        return {"ok": True, "id": tid}

    @app.put("/api/spot/trackers/{tracker_id}")
    def update_tracker(tracker_id: int, req: TrackerUpdateReq):
        updates = {k: v for k, v in req.model_dump().items() if v is not None}
        ok = db_mgr.update_tracker(tracker_id, updates)
        if not ok:
            raise HTTPException(status_code=404, detail="Không tìm thấy cấu hình theo dõi.")
        return {"ok": True}

    @app.delete("/api/spot/trackers/{tracker_id}")
    def delete_tracker(tracker_id: int):
        ok = db_mgr.delete_tracker(tracker_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Không tìm thấy cấu hình theo dõi.")
        return {"ok": True}

    # --- Lab Config Persistence (SQLite app_settings) ---
    @app.get("/api/spot/settings/lab-config")
    def get_lab_config():
        raw = db_mgr.get_setting("lab_config_json", "")
        if not raw:
            return {"config": None}
        try:
            return {"config": json.loads(raw)}
        except Exception:
            return {"config": None}

    @app.post("/api/spot/settings/lab-config")
    def save_lab_config(payload: Dict[str, Any]):
        cfg = payload.get("config", payload) if isinstance(payload, dict) else {}
        db_mgr.set_setting("lab_config_json", json.dumps(cfg, ensure_ascii=False))
        return {"ok": True}

    # --- Telegram Settings ---
    @app.get("/api/spot/settings/telegram")
    def get_telegram_settings():
        token = db_mgr.get_setting("telegram_bot_token", "")
        chat_id = db_mgr.get_setting("telegram_chat_id", "")
        masked = (token[:6] + "..." + token[-4:]) if len(token) > 12 else ("Đã cấu hình" if token else "")
        return {"configured": bool(token and chat_id), "bot_token_masked": masked, "chat_id": chat_id}

    @app.post("/api/spot/settings/telegram")
    def save_telegram_settings(req: TelegramSettingsReq):
        db_mgr.set_setting("telegram_bot_token", req.bot_token.strip())
        db_mgr.set_setting("telegram_chat_id", req.chat_id.strip())
        return {"ok": True}

    @app.post("/api/spot/settings/telegram/test")
    def test_telegram():
        token = db_mgr.get_setting("telegram_bot_token", "")
        chat_id = db_mgr.get_setting("telegram_chat_id", "")
        notifier = TelegramNotifier(token, chat_id)
        res = notifier.send_message("<b>MIS Quant Lab</b>: Kết nối Telegram cảnh báo Crypto Spot thành công!")
        db_mgr.add_signal_log(
            config_name="Hệ thống Telegram",
            symbol="ALL",
            timeframe="-",
            event_type="TEST TELEGRAM",
            price=None,
            summary="Kiểm tra kết nối Bot" if res.get("ok") else (res.get("error") or "Chưa cấu hình Bot"),
            telegram_sent=bool(res.get("ok")),
        )
        return res

    app.include_router(create_vnstock_router(BASE_DIR, db_mgr, candle_store))
    return app


app = create_app()
