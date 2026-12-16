import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

from core.database import DatabaseManager
from core.parquet_store import ParquetCandleStore
from modules.spot.telegram_notifier import TelegramNotifier
from modules.vnstock.backtester import VnStockBacktester
from modules.vnstock.data_fetcher import INDEX_SYMBOLS, VnStockDataFetcher
from modules.vnstock.excel_exporter import export_vn_backtest_excel
from modules.vnstock.indicators import compute_vnstock_indicator, list_vnstock_indicator_metadata
from modules.vnstock.macro_rates import DEFAULT_VN_MACRO_INPUTS, get_macro_history, sync_live_macro_rates
from modules.vnstock.optimizer import VnStockOptimizer
from modules.vnstock.quant_advisor import analyze_vn_top_configs
from modules.vnstock.fundamental_screener import (
    VN_STRATEGIC_SECTORS,
    SYMBOL_SECTOR_MAP,
    VnFundamentalScreener,
)






def _resample_ohlcv(df_1d: pd.DataFrame, rule: str) -> pd.DataFrame:
    if df_1d.empty:
        return df_1d
    df_tmp = df_1d.copy()
    dt_idx = pd.to_datetime(df_tmp["timestamp_ms"], unit="ms", utc=True).dt.tz_convert("Asia/Ho_Chi_Minh")
    df_tmp["_dt"] = dt_idx
    df_tmp = df_tmp.set_index("_dt")
    try:
        agg = df_tmp.resample(rule).agg({
            "timestamp_ms": "last",
            "open": "first",
            "high": "max",
            "low": "min",
            "close": "last",
            "volume": "sum",
        })
    except ValueError:
        fallback_rule = "M" if rule == "ME" else rule
        agg = df_tmp.resample(fallback_rule).agg({
            "timestamp_ms": "last",
            "open": "first",
            "high": "max",
            "low": "min",
            "close": "last",
            "volume": "sum",
        })
    agg = agg.dropna(subset=["close", "timestamp_ms"]).reset_index(drop=True)
    if not agg.empty:
        agg["timestamp_ms"] = agg["timestamp_ms"].astype("int64")
    return agg


def _load_vn_tf_df(candle_store, exchange: str, symbol: str, timeframe: str) -> pd.DataFrame:
    tf_raw = timeframe.strip()
    tf_low = tf_raw.lower()
    if tf_raw == "1M" or tf_low == "1m":
        df = candle_store.load_ohlcv("vnstock", exchange, symbol, "1M")
        if df.empty:
            df_1d = candle_store.load_ohlcv("vnstock", exchange, symbol, "1d")
            df = _resample_ohlcv(df_1d, "ME") if not df_1d.empty else df_1d
    elif tf_low == "4h":
        df = candle_store.load_ohlcv("vnstock", exchange, symbol, "4h")
        if df.empty:
            df_1h = candle_store.load_ohlcv("vnstock", exchange, symbol, "1h")
            if not df_1h.empty:
                try:
                    df = _resample_ohlcv(df_1h, "4h")
                except ValueError:
                    df = _resample_ohlcv(df_1h, "4H")
            else:
                df = df_1h
    elif tf_low == "1w":
        df = candle_store.load_ohlcv("vnstock", exchange, symbol, "1w")
        if df.empty:
            df_1d = candle_store.load_ohlcv("vnstock", exchange, symbol, "1d")
            df = _resample_ohlcv(df_1d, "W-FRI") if not df_1d.empty else df_1d
    else:
        df = candle_store.load_ohlcv("vnstock", exchange, symbol, tf_low)

    if not df.empty and "datetime_vn" not in df.columns and "timestamp_ms" in df.columns:
        df = df.copy()
        df["datetime_vn"] = (
            pd.to_datetime(df["timestamp_ms"], unit="ms", utc=True)
            .dt.tz_convert("Asia/Ho_Chi_Minh")
            .dt.strftime("%Y-%m-%d %H:%M")
        )
    return df


class VnSymbolAddReq(BaseModel):
    symbol: str
    exchange: Optional[str] = None


class VnSyncReq(BaseModel):
    exchange: Optional[str] = None
    symbol: str
    timeframe: str = "1d"
    lookback_days: int = 1825
    start_date: Optional[str] = None
    end_date: Optional[str] = None


class VnSyncAllReq(BaseModel):
    symbol: Optional[str] = None
    timeframes: Optional[List[str]] = None
    lookback_days: int = 1825


class VnBacktestReq(BaseModel):
    exchange: str = "hose"
    symbol: str = "FPT"
    timeframe: str = "1d"
    initial_capital: float = 100_000_000.0
    buy_fee_pct: float = 0.15
    sell_fee_pct: float = 0.15
    sell_tax_pct: float = 0.10
    slippage_pct: float = 0.05
    sizing_mode: str = "compound_100"
    fixed_order_vnd: float = 100_000_000.0
    position_pct: float = 50.0
    max_order_vnd: float = 0.0
    enforce_t2: bool = True
    min_avg_val_bn: float = 0.0
    require_vni_uptrend: bool = False
    cooldown_bars: int = 0
    min_trades: Optional[int] = None
    max_mdd_abs: float = 60.0
    combo_mode: str = "all"
    sell_combo_mode: str = "all"
    start_date: Optional[str] = None
    end_date: Optional[str] = None
    buy_specs: Dict[str, Any]
    sell_specs: Dict[str, Any]


class VnAnalyzeTop10Req(BaseModel):
    top_results: List[Dict[str, Any]]
    current_request: Dict[str, Any]


class VnExportExcelReq(BaseModel):
    symbol: str
    timeframe: str
    results: List[Dict[str, Any]]
    top_n: int = 10


class VnPresetCreateReq(BaseModel):
    name: str
    exchange: str = "hose"
    symbol: str
    timeframe: str = "1d"
    params: Dict[str, Any]
    roi_pct: float = 0.0
    mdd_pct: float = 0.0


class VnTrackerCreateReq(BaseModel):
    config_name: str
    exchange: str = "hose"
    symbol: str
    timeframe: str = "1d"
    params: Dict[str, Any]
    telegram_enabled: bool = True


class VnTrackerUpdateReq(BaseModel):
    telegram_enabled: Optional[bool] = None
    status: Optional[str] = None


class VnTrackerConfirmReq(BaseModel):
    action: str
    price: Optional[float] = None
    shares: Optional[int] = None


def create_vnstock_router(base_dir: Path, db_mgr: DatabaseManager, candle_store: ParquetCandleStore) -> APIRouter:
    router = APIRouter()
    fetcher = VnStockDataFetcher(db_mgr, candle_store)
    fund_screener = VnFundamentalScreener(db_mgr.db_path)
    fetcher.seed_default_watchlist()

    def _load_vni_1d():
        return candle_store.load_ohlcv("vnstock", "hose", "VNINDEX", "1d")

    def _get_macro_inputs(auto_sync: bool = False) -> Dict[str, Any]:
        if auto_sync:
            return sync_live_macro_rates(db_mgr, force=False)
        merged = dict(DEFAULT_VN_MACRO_INPUTS)
        raw = db_mgr.get_setting("vnstock_macro_inputs_json", "")
        if raw:
            try:
                saved = json.loads(raw)
                if isinstance(saved, dict):
                    merged.update(saved)
            except Exception:
                pass
        return merged

    def _evaluate_vn_macro_regime(vni_summary: Optional[Dict[str, Any]], auto_sync: bool = False) -> Dict[str, Any]:
        inp = _get_macro_inputs(auto_sync=auto_sync)
        policy = float(inp.get("policy_rate", 4.5))
        interbank = float(inp.get("interbank_on", 4.3))
        deposit = float(inp.get("deposit_12m", 6.8))
        credit = float(inp.get("credit_growth", 14.4))
        pe = float(inp.get("pe_vnindex", 13.8))
        tightening = bool(inp.get("sbv_tightening", False))

        vni_uptrend = bool(vni_summary.get("uptrend")) if vni_summary else None
        vs_ema200 = float(vni_summary.get("vs_ema200_pct", 0.0)) if vni_summary else 0.0

        reasons = [
            f"LS điều hành {policy:g}%",
            f"LS qua đêm LNH {interbank:g}%",
            f"Huy động 12T ~{deposit:g}%",
            f"Tín dụng +{credit:g}%",
        ]
        if vni_summary is not None:
            reasons.append("VNINDEX trên EMA(200)" if vni_uptrend else f"VNINDEX dưới EMA(200) ({vs_ema200:+.1f}%)")

        if policy >= 5.0 or tightening or (interbank >= 4.8 and vni_uptrend is False and vs_ema200 <= -5.0):
            phase = "phase_3b"
            sizing_pct = 20
        elif interbank >= 2.8 or deposit >= 6.0 or pe > 16.5 or (vni_uptrend is False):
            phase = "phase_3a"
            sizing_pct = 50
        else:
            phase = "phase_12"
            sizing_pct = 100

        return {
            "phase": phase,
            "sizing_pct": sizing_pct,
            "auto": True,
            "inputs": inp,
            "reason": " • ".join(reasons),
            "history": get_macro_history(db_mgr),
        }

    def _eval_vn_tracker_live(tracker: Dict[str, Any]) -> Dict[str, Any]:
        sym = tracker["symbol"].upper()
        ex = fetcher.infer_exchange(sym, tracker.get("exchange"))
        tf = tracker["timeframe"].lower()
        df = candle_store.load_ohlcv("vnstock", ex, sym, tf)
        if df.empty or len(df) < 20:
            return {
                "has_data": False,
                "signal_state": "CHƯA CÓ DỮ LIỆU",
                "met_count": 0,
                "total_conds": 0,
                "checklist": [],
                "tplus_ready": True,
                "tplus_note": "",
            }

        params = tracker.get("params") or {}
        buy_cfg = params.get("buy") or {}
        sell_cfg = params.get("sell") or {}
        user_pos = params.get("user_position") or {"state": "flat"}
        vni_df = _load_vni_1d()

        idx = -1
        c_price = float(df["close"].iloc[idx])
        c_time = str(df["datetime_vn"].iloc[idx])

        rsi_s = compute_vnstock_indicator(df, "RSI", {"period": 14})
        mfi_s = compute_vnstock_indicator(df, "MFI", {"period": 14})
        rsi_v = float(rsi_s.iloc[idx])
        mfi_v = float(mfi_s.iloc[idx])

        checks = []
        if buy_cfg.get("buy_sepa_stage2"):
            sv = float(compute_vnstock_indicator(df, "SEPA_STAGE2", {}).iloc[idx])
            checks.append({"label": "Minervini SEPA GĐ2 (Giá>EMA50>150>200)", "ok": sv > 0.5, "detail": "Đạt chuẩn GĐ2" if sv > 0.5 else "Chưa đạt"})

        if buy_cfg.get("buy_ema_cross"):
            ef, es = buy_cfg["buy_ema_cross"]
            ef_v = float(compute_vnstock_indicator(df, "EMA", {"period": int(ef)}).iloc[idx])
            es_v = float(compute_vnstock_indicator(df, "EMA", {"period": int(es)}).iloc[idx])
            checks.append({"label": f"EMA({ef}) > EMA({es})", "ok": ef_v > es_v, "detail": f"{ef_v:,.0f}đ vs {es_v:,.0f}đ"})

        if buy_cfg.get("buy_price_vs_ema") is not None:
            ep = int(buy_cfg["buy_price_vs_ema"])
            ev = float(compute_vnstock_indicator(df, "EMA", {"period": ep}).iloc[idx])
            mode = buy_cfg.get("buy_price_vs_ema_dir", "above")
            ok = (c_price > ev) if mode == "above" else (c_price < ev)
            checks.append({"label": f"Giá {'>' if mode == 'above' else '<'} EMA({ep})", "ok": ok, "detail": f"{c_price:,.0f}đ vs {ev:,.0f}đ"})

        if buy_cfg.get("buy_rs_vni") is not None:
            thr = float(buy_cfg["buy_rs_vni"])
            rv = float(compute_vnstock_indicator(df, "RS_VNINDEX", {"period": 20}, vnindex_df=vni_df).iloc[idx])
            checks.append({"label": f"RS vs VNI(20) > {thr:+.1f}%", "ok": rv > thr, "detail": f"Hiện tại: {rv:+.1f}%"})

        if buy_cfg.get("buy_52w_high") is not None:
            thr = float(buy_cfg["buy_52w_high"])
            hv = float(compute_vnstock_indicator(df, "PCT_FROM_52W_HIGH", {"lookback": 250}).iloc[idx])
            checks.append({"label": f"Cách đỉnh 52W > {thr:.0f}%", "ok": hv > thr, "detail": f"Hiện tại: {hv:+.1f}%"})

        if buy_cfg.get("buy_bb_width") is not None:
            thr = float(buy_cfg["buy_bb_width"])
            bw = float(compute_vnstock_indicator(df, "BB_WIDTH", {"period": 20, "std": 2.0}).iloc[idx])
            checks.append({"label": f"Siết nền VCP (BBW < {thr:.0f}%)", "ok": bw < thr, "detail": f"Hiện tại: {bw:.1f}%"})

        if buy_cfg.get("buy_cmf") is not None:
            thr = float(buy_cfg["buy_cmf"])
            cv = float(compute_vnstock_indicator(df, "CMF", {"period": 20}).iloc[idx])
            checks.append({"label": f"CMF(20) > {thr:.2f}", "ok": cv > thr, "detail": f"Hiện tại: {cv:+.3f}"})

        if buy_cfg.get("buy_adx") is not None:
            thr = float(buy_cfg["buy_adx"])
            av = float(compute_vnstock_indicator(df, "ADX", {"period": 14}).iloc[idx])
            checks.append({"label": f"ADX(14) > {thr:.0f}", "ok": av > thr, "detail": f"Hiện tại: {av:.1f}"})

        if buy_cfg.get("buy_graham_disc") is not None:
            thr = float(buy_cfg["buy_graham_disc"])
            gv = float(compute_vnstock_indicator(df, "DISC_EMA200", {"period": 200}).iloc[idx])
            checks.append({"label": f"Graham Chiết khấu < {thr:.0f}%", "ok": gv < thr, "detail": f"Hiện tại: {gv:+.1f}%"})

        if buy_cfg.get("buy_vol") is not None:
            thr = float(buy_cfg["buy_vol"])
            vv = float(compute_vnstock_indicator(df, "VOL_RATIO", {"period": 20}).iloc[idx])
            checks.append({"label": f"Vol > {thr:.1f}x MA20", "ok": vv > thr, "detail": f"Hiện tại: {vv:.2f}x"})

        if buy_cfg.get("buy_rsi") is not None:
            thr = float(buy_cfg["buy_rsi"])
            checks.append({"label": f"RSI(14) < {thr:g}", "ok": rsi_v < thr, "detail": f"Hiện tại: {rsi_v:.1f}"})

        if buy_cfg.get("buy_rsi_gt") is not None:
            thr = float(buy_cfg["buy_rsi_gt"])
            checks.append({"label": f"RSI(14) > {thr:g}", "ok": rsi_v > thr, "detail": f"Hiện tại: {rsi_v:.1f}"})

        if buy_cfg.get("buy_mfi") is not None:
            thr = float(buy_cfg["buy_mfi"])
            checks.append({"label": f"MFI(14) < {thr:g}", "ok": mfi_v < thr, "detail": f"Hiện tại: {mfi_v:.1f}"})

        if buy_cfg.get("buy_macd") is not None:
            thr = float(buy_cfg["buy_macd"])
            mv = float(compute_vnstock_indicator(df, "MACD_HIST", {}).iloc[idx])
            checks.append({"label": f"MACD Hist > {thr:g}", "ok": mv > thr, "detail": f"Hiện tại: {mv:,.0f}"})

        if not checks:
            checks.append({"label": "RSI(14) tham chiếu", "ok": rsi_v < 45, "detail": f"RSI {rsi_v:.1f} • MFI {mfi_v:.1f}"})

        met = sum(1 for c in checks if c["ok"])
        tot = len(checks)
        if met == tot and tot > 0:
            sig_state = "TÍN HIỆU MUA"
        elif met >= max(1, tot - 1) and tot > 1:
            sig_state = "SẮP ĐẠT"
        else:
            sig_state = "CHỜ MUA"

        # Kiểm tra T+2.5 & điểm thoát nếu đang giữ cổ phiếu
        tplus_ready = True
        tplus_note = ""
        sl_price = None
        if user_pos.get("state") == "open" and user_pos.get("entry_price"):
            ep = float(user_pos["entry_price"])
            entry_dt = str(user_pos.get("entry_time") or "")[:10]
            if entry_dt:
                days_list = sorted(df["datetime_vn"].astype(str).str[:10].unique().tolist())
                cur_d = c_time[:10]
                if entry_dt in days_list and cur_d in days_list:
                    diff_d = days_list.index(cur_d) - days_list.index(entry_dt)
                    if diff_d < 2:
                        tplus_ready = False
                        tplus_note = f"Hàng đang về (T+{diff_d}), chưa được bán (chờ chiều T+2)"
                    else:
                        tplus_note = f"Hàng đã về (T+{diff_d}) — Sẵn sàng bán"

            sell_hit = False
            if sell_cfg.get("sell_stop_loss") is not None:
                sl_price = round(ep * (1.0 - abs(float(sell_cfg["sell_stop_loss"])) / 100.0), 0)
                if c_price <= sl_price:
                    sell_hit = True
            tp_plan = sell_cfg.get("sell_tp_plan") or {}
            trail_pct = sell_cfg.get("sell_trailing_pct") or tp_plan.get("tp3_trail_pct")
            if trail_pct:
                sub = df[df["datetime_vn"] >= str(user_pos.get("entry_time") or "")] if user_pos.get("entry_time") else df.tail(20)
                pk = max(ep, float(sub["high"].max()) if not sub.empty else c_price)
                tp_sl = round(pk * (1.0 - abs(float(trail_pct)) / 100.0), 0)
                if sl_price is None or tp_sl > sl_price:
                    sl_price = tp_sl
                if c_price <= tp_sl:
                    sell_hit = True
            if sell_cfg.get("sell_rsi_gt") is not None and rsi_v > float(sell_cfg["sell_rsi_gt"]):
                sell_hit = True

            if sell_hit:
                sig_state = "TÍN HIỆU BÁN (CHỜ T+2)" if not tplus_ready else "TÍN HIỆU BÁN"
            else:
                sig_state = "ĐANG GIỮ"

        return {
            "has_data": True,
            "signal_state": sig_state,
            "met_count": met,
            "total_conds": tot,
            "checklist": checks,
            "closed_time": c_time,
            "closed_price": round(c_price, 0),
            "current_price": round(c_price, 0),
            "rsi_14": round(rsi_v, 1),
            "mfi_14": round(mfi_v, 1),
            "user_position": user_pos,
            "sl_price": sl_price,
            "tplus_ready": tplus_ready,
            "tplus_note": tplus_note,
        }

    @router.get("/vnstock", response_class=HTMLResponse)
    def serve_vnstock_ui():
        ui_path = base_dir / "web" / "vnstock.html"
        if not ui_path.exists():
            return HTMLResponse("<h1>Chưa tìm thấy giao diện web/vnstock.html</h1>", status_code=404)
        return HTMLResponse(ui_path.read_text(encoding="utf-8"), headers={"Cache-Control": "no-store, no-cache, must-revalidate"})


    @router.get("/api/vnstock/candles")
    def vn_get_candles(
        symbol: str,
        exchange: Optional[str] = None,
        timeframe: str = "1d",
        limit: int = 800,
        ema_fast: int = 20,
        ema_slow: int = 50,
    ):
        sym = symbol.strip().upper()
        ex = fetcher.infer_exchange(sym, exchange)
        tf = "1M" if timeframe.strip() == "1M" else timeframe.strip().lower()
        df = _load_vn_tf_df(candle_store, ex, sym, tf)
        if df.empty:
            return {"symbol": sym, "exchange": ex, "timeframe": tf, "candles": []}

        ef_s = compute_vnstock_indicator(df, "EMA", {"period": ema_fast})
        es_s = compute_vnstock_indicator(df, "EMA", {"period": ema_slow})
        e200_s = compute_vnstock_indicator(df, "EMA", {"period": 200})
        rsi_s = compute_vnstock_indicator(df, "RSI", {"period": 14})
        mfi_s = compute_vnstock_indicator(df, "MFI", {"period": 14})

        start_idx = max(0, len(df) - max(50, min(limit, 3000)))
        candles = []
        for i in range(start_idx, len(df)):
            row = df.iloc[i]
            candles.append({
                "ts": int(row["timestamp_ms"]),
                "date": str(row["datetime_vn"])[:16],
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": float(row["close"]),
                "volume": float(row["volume"]),
                "ema_fast": None if pd.isna(ef_s.iloc[i]) else round(float(ef_s.iloc[i]), 2),
                "ema_slow": None if pd.isna(es_s.iloc[i]) else round(float(es_s.iloc[i]), 2),
                "ema200": None if pd.isna(e200_s.iloc[i]) else round(float(e200_s.iloc[i]), 2),
                "rsi14": None if pd.isna(rsi_s.iloc[i]) else round(float(rsi_s.iloc[i]), 1),
                "mfi14": None if pd.isna(mfi_s.iloc[i]) else round(float(mfi_s.iloc[i]), 1),
            })
        return {
            "symbol": sym,
            "exchange": ex,
            "timeframe": tf,
            "ema_fast_period": ema_fast,
            "ema_slow_period": ema_slow,
            "candles": candles,
        }

    @router.post("/api/vnstock/evaluate-signal")
    def vn_evaluate_signal(payload: Dict[str, Any]):
        sym = str(payload.get("symbol") or "FPT").strip().upper()
        ex = fetcher.infer_exchange(sym, payload.get("exchange"))
        tf_raw = str(payload.get("timeframe") or "1d").strip()
        tf = "1M" if tf_raw == "1M" else tf_raw.lower()
        params = payload.get("params") or {}
        buy_p = params.get("buy") or {}
        sell_p = params.get("sell") or {}

        df = _load_vn_tf_df(candle_store, ex, sym, tf)
        if df.empty or len(df) < 5:
            return {"ok": False, "detail": f"Chưa có đủ dữ liệu nến cho {sym} ({tf})."}
        vni_df = _load_vni_1d()

        i = len(df) - 1
        ip = max(0, i - 1)
        close = float(df.iloc[i]["close"])
        latest_date = str(df.iloc[i]["datetime_vn"])[:16]

        def _fmt_p(v: float) -> str:
            return f"{round(float(v)):,.0f}đ".replace(",", ".")

        buy_rows = []
        if buy_p.get("buy_sepa_stage2"):
            sepa = compute_vnstock_indicator(df, "SEPA_STAGE2", {"fast": 50, "mid": 150, "slow": 200}, vnindex_df=vni_df)
            e50 = float(compute_vnstock_indicator(df, "EMA", {"period": 50}).iloc[i])
            e150 = float(compute_vnstock_indicator(df, "EMA", {"period": 150}).iloc[i])
            e200 = float(compute_vnstock_indicator(df, "EMA", {"period": 200}).iloc[i])
            ok = bool(float(sepa.iloc[i]) > 0.5)
            buy_rows.append({
                "label": "Minervini SEPA GĐ2 (Giá > EMA50 > EMA150 > EMA200)",
                "current": f"Giá {_fmt_p(close)} | EMA50 {_fmt_p(e50)} | EMA150 {_fmt_p(e150)} | EMA200 {_fmt_p(e200)}",
                "ok": ok,
                "status_text": "Đạt (Đúng cấu trúc Tăng trưởng GĐ2)" if ok else "Chờ (Chưa xếp đủ thứ tự Giá > 50 > 150 > 200 & EMA200 dốc lên)",
            })
        if buy_p.get("buy_ema_cross"):
            pair = buy_p["buy_ema_cross"]
            ef, es = int(pair[0]), int(pair[1])
            s_f = compute_vnstock_indicator(df, "EMA", {"period": ef})
            s_s = compute_vnstock_indicator(df, "EMA", {"period": es})
            vf, vs = float(s_f.iloc[i]), float(s_s.iloc[i])
            ok = vf > vs
            diff = vs - vf
            buy_rows.append({
                "label": f"EMA({ef}) > / cắt lên EMA({es})",
                "current": f"EMA({ef}) {_fmt_p(vf)} vs EMA({es}) {_fmt_p(vs)}",
                "ok": ok,
                "status_text": "Đạt (EMA nhanh đang nằm trên)" if ok else f"Chờ (EMA nhanh cần tăng thêm {_fmt_p(diff)} để cắt lên)",
            })
        if buy_p.get("buy_price_vs_ema") is not None:
            per = int(buy_p["buy_price_vs_ema"])
            ev = float(compute_vnstock_indicator(df, "EMA", {"period": per}).iloc[i])
            pct = ((close / ev) - 1.0) * 100.0 if ev > 0 else 0.0
            ok = close > ev
            buy_rows.append({
                "label": f"Giá > EMA({per})",
                "current": f"Giá {_fmt_p(close)} vs EMA({per}) {_fmt_p(ev)}",
                "ok": ok,
                "status_text": f"Đạt (chênh {pct:+.1f}%)" if ok else f"Chờ (cần tăng vượt {_fmt_p(ev)}, cách {abs(pct):.1f}%)",
            })
        if buy_p.get("buy_rs_vni") is not None:
            thr = float(buy_p["buy_rs_vni"])
            rv = float(compute_vnstock_indicator(df, "RS_VNINDEX", {"period": 20}, vnindex_df=vni_df).iloc[i])
            ok = rv > thr
            buy_rows.append({
                "label": f"Sức mạnh RS vs VNINDEX > {thr:g}%",
                "current": f"{rv:+.2f}%",
                "ok": ok,
                "status_text": f"Đạt (mạnh hơn ngưỡng {rv - thr:+.2f}%)" if ok else f"Chờ (cần khỏe hơn VNINDEX thêm {thr - rv:.2f}%)",
            })
        if buy_p.get("buy_52w_high") is not None:
            thr = float(buy_p["buy_52w_high"])
            pv = float(compute_vnstock_indicator(df, "PCT_FROM_52W_HIGH", {"lookback": 250}).iloc[i])
            ok = pv > thr
            buy_rows.append({
                "label": f"Cách đỉnh 52 tuần > {thr:g}%",
                "current": f"{pv:.1f}%",
                "ok": ok,
                "status_text": f"Đạt (tiệm cận đỉnh, trong vùng {thr:g}%)" if ok else f"Chờ (cần hồi thêm {thr - pv:.1f}% để vào vùng {thr:g}%)",
            })
        if buy_p.get("buy_bb_width") is not None:
            thr = float(buy_p["buy_bb_width"])
            bv = float(compute_vnstock_indicator(df, "BB_WIDTH", {"period": 20, "std": 2.0}).iloc[i])
            ok = bv < thr
            buy_rows.append({
                "label": f"Biên độ VCP (BB Width) < {thr:g}%",
                "current": f"{bv:.2f}%",
                "ok": ok,
                "status_text": f"Đạt (đang siết nền chặt < {thr:g}%)" if ok else f"Chờ (biên độ cần thu hẹp thêm {bv - thr:.2f}%)",
            })
        if buy_p.get("buy_cmf") is not None:
            thr = float(buy_p["buy_cmf"])
            cv = float(compute_vnstock_indicator(df, "CMF", {"period": 20}, vnindex_df=vni_df).iloc[i])
            ok = cv > thr
            buy_rows.append({
                "label": f"Dòng tiền tổ chức CMF(20) > {thr:g}",
                "current": f"{cv:+.3f}",
                "ok": ok,
                "status_text": f"Đạt (dòng tiền vào +{cv - thr:.3f} trên ngưỡng)" if ok else f"Chờ (cần thêm +{thr - cv:.3f} dòng tiền ròng)",
            })
        if buy_p.get("buy_adx") is not None:
            thr = float(buy_p["buy_adx"])
            av = float(compute_vnstock_indicator(df, "ADX", {"period": 14}).iloc[i])
            ok = av > thr
            buy_rows.append({
                "label": f"Xu hướng ADX(14) > {thr:g}",
                "current": f"{av:.1f}",
                "ok": ok,
                "status_text": f"Đạt (xu hướng mạnh +{av - thr:.1f} điểm)" if ok else f"Chờ (cần tăng thêm {thr - av:.1f} điểm)",
            })
        if buy_p.get("buy_graham_disc") is not None:
            thr = float(buy_p["buy_graham_disc"])
            gv = float(compute_vnstock_indicator(df, "GRAHAM_DISCOUNT", {"period": 200}).iloc[i])
            ok = gv < thr
            buy_rows.append({
                "label": f"Graham Chiết khấu vs EMA200 < {thr:g}%",
                "current": f"{gv:+.1f}%",
                "ok": ok,
                "status_text": f"Đạt (đang chiết khấu sâu hơn ngưỡng {abs(gv - thr):.1f}%)" if ok else f"Chờ (giá cần chiết khấu thêm {gv - thr:.1f}%)",
            })
        if buy_p.get("buy_vol") is not None:
            thr = float(buy_p["buy_vol"])
            vr = float(compute_vnstock_indicator(df, "VOLUME_SPIKE", {"period": 20}).iloc[i])
            ok = vr > thr
            buy_rows.append({
                "label": f"Khối lượng nổ > {thr:g}x MA20",
                "current": f"{vr:.2f}x",
                "ok": ok,
                "status_text": f"Đạt (dòng tiền bùng nổ {vr:.2f}x)" if ok else f"Chờ (Vol cần tăng vượt {thr:g}x)",
            })
        if buy_p.get("buy_rsi") is not None:
            thr = float(buy_p["buy_rsi"])
            rv = float(compute_vnstock_indicator(df, "RSI", {"period": 14}).iloc[i])
            ok = rv < thr
            buy_rows.append({
                "label": f"RSI(14) < {thr:g}",
                "current": f"{rv:.2f}",
                "ok": ok,
                "status_text": f"Đạt (thấp hơn ngưỡng {thr - rv:.2f} điểm)" if ok else f"Chờ (cần giảm thêm -{rv - thr:.2f} điểm xuống dưới {thr:g})",
            })
        if buy_p.get("buy_rsi_gt") is not None:
            thr = float(buy_p["buy_rsi_gt"])
            rv = float(compute_vnstock_indicator(df, "RSI", {"period": 14}).iloc[i])
            ok = rv > thr
            buy_rows.append({
                "label": f"RSI(14) > {thr:g}",
                "current": f"{rv:.2f}",
                "ok": ok,
                "status_text": f"Đạt (cao hơn ngưỡng +{rv - thr:.2f} điểm)" if ok else f"Chờ (cần tăng thêm +{thr - rv:.2f} điểm vượt {thr:g})",
            })
        if buy_p.get("buy_mfi") is not None:
            thr = float(buy_p["buy_mfi"])
            mv = float(compute_vnstock_indicator(df, "MFI", {"period": 14}).iloc[i])
            ok = mv < thr
            buy_rows.append({
                "label": f"MFI(14) < {thr:g}",
                "current": f"{mv:.2f}",
                "ok": ok,
                "status_text": f"Đạt (thấp hơn ngưỡng {thr - mv:.2f} điểm)" if ok else f"Chờ (cần giảm thêm -{mv - thr:.2f} điểm xuống dưới {thr:g})",
            })
        if buy_p.get("buy_macd") is not None:
            thr = float(buy_p["buy_macd"])
            mh = float(compute_vnstock_indicator(df, "MACD_HIST", {"fast": 12, "slow": 26, "signal": 9}).iloc[i])
            ok = mh > thr
            buy_rows.append({
                "label": f"MACD Hist > {thr:g}",
                "current": f"{mh:+.2f}",
                "ok": ok,
                "status_text": "Đạt (Histogram đang dương)" if ok else f"Chờ (cần tăng thêm {thr - mh:.2f} để vượt {thr:g})",
            })

        sell_rows = []
        if sell_p.get("sell_ema_cross"):
            pair = sell_p["sell_ema_cross"]
            sf, ss = int(pair[0]), int(pair[1])
            s_f = compute_vnstock_indicator(df, "EMA", {"period": sf})
            s_s = compute_vnstock_indicator(df, "EMA", {"period": ss})
            vf, vs = float(s_f.iloc[i]), float(s_s.iloc[i])
            pf, ps = float(s_f.iloc[ip]), float(s_s.iloc[ip])
            crossed = (vf < vs) and (pf >= ps)
            if crossed:
                st = "Đã kích hoạt BÁN (Vừa cắt xuống ở nến đóng)"
            elif vf < vs:
                st = "Đã nằm dưới từ trước — chờ cắt lên rồi cắt xuống mới (khác trạng thái <)"
            else:
                st = f"An toàn (EMA nhanh đang cao hơn {_fmt_p(vf - vs)})"
            sell_rows.append({
                "label": f"EMA({sf}) cắt xuống EMA({ss})",
                "current": f"EMA({sf}) {_fmt_p(vf)} vs EMA({ss}) {_fmt_p(vs)}",
                "triggered": crossed,
                "status_text": st,
            })
        if sell_p.get("sell_price_below_ema") is not None:
            per = int(sell_p["sell_price_below_ema"])
            ev = float(compute_vnstock_indicator(df, "EMA", {"period": per}).iloc[i])
            below = close < ev
            pct = ((close / ev) - 1.0) * 100.0 if ev > 0 else 0.0
            sell_rows.append({
                "label": f"Giá thủng EMA({per})",
                "current": f"Giá {_fmt_p(close)} vs EMA({per}) {_fmt_p(ev)}",
                "triggered": below,
                "status_text": f"Đang nằm dưới EMA({per}) ({pct:.1f}%)" if below else f"An toàn (cao hơn EMA({per}) +{pct:.1f}%)",
            })
        if sell_p.get("sell_rsi_gt") is not None:
            thr = float(sell_p["sell_rsi_gt"])
            rv = float(compute_vnstock_indicator(df, "RSI", {"period": 14}).iloc[i])
            trig = rv > thr
            sell_rows.append({
                "label": f"RSI(14) quá mua > {thr:g}",
                "current": f"{rv:.2f}",
                "triggered": trig,
                "status_text": f"Đạt ngưỡng chốt lời (>{thr:g})" if trig else f"Chưa đạt (cách ngưỡng +{thr - rv:.1f} điểm)",
            })
        if sell_p.get("sell_macd_lt") is not None:
            thr = float(sell_p["sell_macd_lt"])
            mh = float(compute_vnstock_indicator(df, "MACD_HIST", {"fast": 12, "slow": 26, "signal": 9}).iloc[i])
            trig = mh < thr
            sell_rows.append({
                "label": f"MACD Hist < {thr:g}",
                "current": f"{mh:+.2f}",
                "triggered": trig,
                "status_text": "Động lượng suy yếu (< ngưỡng)" if trig else "Động lượng vẫn giữ trên ngưỡng",
            })
        if sell_p.get("sell_trailing_pct") is not None:
            pct = float(sell_p["sell_trailing_pct"])
            sell_rows.append({
                "label": f"Trailing Stop (-{pct:g}% từ đỉnh)",
                "current": "Áp dụng khi có vị thế mở (tuân thủ T+2.5 & giá sàn)",
                "triggered": False,
                "status_text": "Theo dõi tự động theo giá đỉnh sau khi mua",
            })
        if sell_p.get("sell_trailing_atr") is not None:
            mult = float(sell_p["sell_trailing_atr"])
            atr_v = float(compute_vnstock_indicator(df, "ATR", {"period": 14}).iloc[i])
            sell_rows.append({
                "label": f"Trailing {mult:g}x ATR(14)",
                "current": f"ATR(14) = {_fmt_p(atr_v)} • Biên cắt ~{_fmt_p(atr_v * mult)}",
                "triggered": False,
                "status_text": "Áp dụng khi vào lệnh (bảo vệ lãi theo biến động)",
            })
        if sell_p.get("sell_stop_loss") is not None:
            sl = float(sell_p["sell_stop_loss"])
            sell_rows.append({
                "label": f"Stop Loss cố định -{sl:g}%",
                "current": "Áp dụng khi vào lệnh (chỉ thoát khi hàng về T+2.5 & không khóa sàn)",
                "triggered": False,
                "status_text": "Chưa có vị thế mở",
            })
        if sell_p.get("sell_take_profit") is not None:
            tp = float(sell_p["sell_take_profit"])
            sell_rows.append({
                "label": f"Chốt lời cố định +{tp:g}%",
                "current": "Áp dụng khi vào lệnh",
                "triggered": False,
                "status_text": "Chưa có vị thế mở",
            })
        if sell_p.get("sell_tp_plan"):
            tp = sell_p["sell_tp_plan"]
            sell_rows.append({
                "label": f"Chốt lời từng phần TP1 +{tp.get('tp1_pct', 12):g}% / TP2 +{tp.get('tp2_pct', 25):g}% / Trail -{tp.get('tp3_trail_pct', 7):g}%",
                "current": "Áp dụng theo lô 100 cổ phiếu khi mở lệnh",
                "triggered": False,
                "status_text": "Sẵn sàng quản trị vị thế",
            })

        passed_buy = sum(1 for x in buy_rows if x["ok"])
        return {
            "ok": True,
            "symbol": sym,
            "exchange": ex,
            "timeframe": tf,
            "latest_date": latest_date,
            "latest_close": close,
            "buy_rows": buy_rows,
            "sell_rows": sell_rows,
            "passed_buy": passed_buy,
            "total_buy": len(buy_rows),
            "all_buy_met": len(buy_rows) > 0 and passed_buy == len(buy_rows),
        }

    @router.get("/api/vnstock/indicators")
    def vn_indicators():
        return {"indicators": list_vnstock_indicator_metadata()}

    @router.get("/api/vnstock/overview")
    def vn_overview(with_fundamentals: bool = False):
        symbols = db_mgr.list_symbols("vnstock")
        vni_df = _load_vni_1d()
        radar = []
        vni_summary = None

        if not vni_df.empty and len(vni_df) >= 20:
            vc = float(vni_df["close"].iloc[-1])
            vp = float(vni_df["close"].iloc[-2])
            v_ema200 = float(compute_vnstock_indicator(vni_df, "EMA", {"period": 200}).iloc[-1])
            v_rsi = float(compute_vnstock_indicator(vni_df, "RSI", {"period": 14}).iloc[-1])

            v_1w = _resample_ohlcv(vni_df, "W-FRI")
            v_rsi_1w = float(compute_vnstock_indicator(v_1w, "RSI", {"period": 14}).iloc[-1]) if len(v_1w) >= 15 else None

            v_1m = _resample_ohlcv(vni_df, "ME")
            v_rsi_1m = float(compute_vnstock_indicator(v_1m, "RSI", {"period": 14}).iloc[-1]) if len(v_1m) >= 15 else None

            vni_summary = {
                "price": round(vc, 2),
                "chg_pct": round((vc / vp - 1.0) * 100.0, 2) if vp else 0.0,
                "ema200": round(v_ema200, 2),
                "vs_ema200_pct": round((vc / v_ema200 - 1.0) * 100.0, 1) if v_ema200 else 0.0,
                "rsi_14": round(v_rsi, 1),
                "rsi_1w": round(v_rsi_1w, 1) if v_rsi_1w is not None else None,
                "rsi_1m": round(v_rsi_1m, 1) if v_rsi_1m is not None else None,
                "uptrend": vc > v_ema200,
                "last_date": str(vni_df["datetime_vn"].iloc[-1])[:10],
            }

        for item in symbols:
            sym = item["symbol"].upper()
            ex = fetcher.infer_exchange(sym, item.get("exchange"))
            df_1d = candle_store.load_ohlcv("vnstock", ex, sym, "1d")
            df_1w = candle_store.load_ohlcv("vnstock", ex, sym, "1w")
            df_1h = candle_store.load_ohlcv("vnstock", ex, sym, "1h")

            ind_1d = None
            last_price = None
            chg_pct = None
            avg_val_bn = None
            if not df_1d.empty and len(df_1d) >= 2:
                last_price = float(df_1d["close"].iloc[-1])
                prev_p = float(df_1d["close"].iloc[-2])
                chg_pct = round((last_price / prev_p - 1.0) * 100.0, 2) if prev_p else 0.0
                if len(df_1d) >= 20:
                    r14 = float(compute_vnstock_indicator(df_1d, "RSI", {"period": 14}).iloc[-1])
                    m14 = float(compute_vnstock_indicator(df_1d, "MFI", {"period": 14}).iloc[-1])
                    e200 = float(compute_vnstock_indicator(df_1d, "EMA", {"period": 200}).iloc[-1])
                    cmf = float(compute_vnstock_indicator(df_1d, "CMF", {"period": 20}).iloc[-1])
                    rs = float(compute_vnstock_indicator(df_1d, "RS_VNINDEX", {"period": 20}, vnindex_df=vni_df).iloc[-1])
                    sepa = float(compute_vnstock_indicator(df_1d, "SEPA_STAGE2", {}).iloc[-1]) > 0.5
                    avg_val_bn = round(float(compute_vnstock_indicator(df_1d, "AVG_VALUE_20D", {}).iloc[-1]), 1)
                    ind_1d = {
                        "rsi_14": round(r14, 1),
                        "mfi_14": round(m14, 1),
                        "cmf_20": round(cmf, 2),
                        "rs_vni": round(rs, 1),
                        "sepa_stage2": sepa,
                        "vs_ema200_pct": round((last_price / e200 - 1.0) * 100.0, 1) if e200 else 0.0,
                    }

            fund = fetcher.fetch_fundamental_snapshot(sym) if with_fundamentals else None
            radar.append({
                "exchange": ex,
                "symbol": sym,
                "is_index": sym in INDEX_SYMBOLS,
                "last_price": last_price,
                "chg_24h_pct": chg_pct,
                "avg_val_bn": avg_val_bn,
                "ind_1d": ind_1d,
                "fundamental": fund,
                "tf_counts": {"1d": len(df_1d), "1w": len(df_1w), "1h": len(df_1h)},
                "first_1d": str(df_1d["datetime_vn"].iloc[0])[:10] if not df_1d.empty else None,
                "last_1d": str(df_1d["datetime_vn"].iloc[-1])[:10] if not df_1d.empty else None,
            })

        swr_refreshing = False
        try:
            expected_dt = fetcher.latest_expected_hose_date_str()
            stale_targets = [
                {"exchange": x["exchange"], "symbol": x["symbol"]}
                for x in radar
                if x.get("last_1d") and x["last_1d"] < expected_dt
            ]
            if stale_targets and not getattr(fetcher, "_swr_running", False):
                import threading
                fetcher._swr_running = True
                swr_refreshing = True

                def _bg_delta_sync(tgts):
                    try:
                        for t in tgts:
                            try:
                                fetcher.sync_symbol(t["exchange"], t["symbol"], "1d", smart=True)
                                fetcher.sync_symbol(t["exchange"], t["symbol"], "1w", smart=True)
                            except Exception:
                                pass
                    finally:
                        fetcher._swr_running = False

                threading.Thread(target=_bg_delta_sync, args=(stale_targets,), daemon=True).start()
        except Exception:
            pass

        return {
            "vni_summary": vni_summary,
            "macro_regime": _evaluate_vn_macro_regime(vni_summary, auto_sync=True),
            "radar": radar,
            "presets": db_mgr.list_presets("vnstock"),
            "trackers": db_mgr.list_trackers("vnstock"),
            "swr_refreshing": swr_refreshing,
        }

    @router.post("/api/vnstock/watchlist")
    def vn_add_watchlist(req: VnSymbolAddReq):
        sym = req.symbol.strip().upper()
        try:
            info = fetcher.validate_symbol_and_exchange(sym, req.exchange)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        ex = info["exchange"]
        db_mgr.add_symbol("vnstock", ex, sym)
        return {"ok": True, "symbol": sym, "exchange": ex, "auto_corrected": info["auto_corrected"]}

    @router.delete("/api/vnstock/watchlist")
    def vn_del_watchlist(exchange: str, symbol: str):
        db_mgr.remove_symbol("vnstock", exchange.lower(), symbol.upper())
        return {"ok": True}

    @router.post("/api/vnstock/sync")
    def vn_sync_one(req: VnSyncReq):
        sym = req.symbol.strip().upper()
        ex = fetcher.infer_exchange(sym, req.exchange)
        try:
            res = fetcher.sync_symbol(ex, sym, req.timeframe, req.lookback_days, req.start_date, req.end_date)
            return res
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Lỗi tải dữ liệu {sym}: {exc}")

    @router.post("/api/vnstock/sync-all")
    def vn_sync_all(req: VnSyncAllReq):
        from concurrent.futures import ThreadPoolExecutor
        raw_tfs = req.timeframes or ["1d", "1w"]
        tfs = sorted(raw_tfs, key=lambda x: 0 if x.lower() == "1d" else 1)
        targets = [{"exchange": fetcher.infer_exchange(req.symbol), "symbol": req.symbol.upper()}] if req.symbol else db_mgr.list_symbols("vnstock")

        def _sync_one_target(tgt):
            rows = []
            for tf in tfs:
                try:
                    res = fetcher.sync_symbol(tgt["exchange"], tgt["symbol"], tf, req.lookback_days, smart=True)
                    rows.append({"symbol": tgt["symbol"], "tf": tf, "total_rows": res["total_rows"], "mode": res.get("mode")})
                except Exception as exc:
                    rows.append({"symbol": tgt["symbol"], "tf": tf, "error": str(exc)})
            return rows

        out = []
        with ThreadPoolExecutor(max_workers=4) as pool:
            for res_list in pool.map(_sync_one_target, targets):
                out.extend(res_list)
        return {"ok": True, "count": len(out), "results": out}

    @router.get("/api/vnstock/data-range")
    def vn_data_range(exchange: str = "hose", symbol: str = "FPT", timeframe: str = "1d"):
        ex = fetcher.infer_exchange(symbol, exchange)
        df = candle_store.load_ohlcv("vnstock", ex, symbol.upper(), timeframe.lower())
        if df.empty:
            return {"rows": 0, "first_vn": None, "last_vn": None}
        return {"rows": len(df), "first_vn": str(df["datetime_vn"].iloc[0]), "last_vn": str(df["datetime_vn"].iloc[-1])}

    @router.post("/api/vnstock/backtest")
    def vn_backtest(req: VnBacktestReq):
        sym = req.symbol.strip().upper()
        ex = fetcher.infer_exchange(sym, req.exchange)
        df = candle_store.load_ohlcv("vnstock", ex, sym, req.timeframe.lower())
        if df.empty:
            raise HTTPException(status_code=404, detail=f"Chưa có dữ liệu cục bộ cho {sym} ({req.timeframe}). Hãy bấm 'Tải / Cập nhật Nến' trước.")
        if req.start_date:
            df = df[df["datetime_vn"] >= f"{req.start_date.strip()} 00:00:00"]
        if req.end_date:
            df = df[df["datetime_vn"] <= f"{req.end_date.strip()} 23:59:59"]
        df = df.reset_index(drop=True)
        if len(df) < 30:
            raise HTTPException(status_code=400, detail=f"Khoảng ngày đã chọn chỉ có {len(df)} phiên (cần tối thiểu 30 phiên).")

        vni_df = _load_vni_1d()
        bt = VnStockBacktester(
            initial_capital=req.initial_capital,
            buy_fee_pct=req.buy_fee_pct,
            sell_fee_pct=req.sell_fee_pct,
            sell_tax_pct=req.sell_tax_pct,
            slippage_pct=req.slippage_pct,
            exchange=ex,
            sizing_mode=req.sizing_mode,
            fixed_order_vnd=req.fixed_order_vnd,
            position_pct=req.position_pct,
            max_order_vnd=req.max_order_vnd,
            enforce_t2=req.enforce_t2,
            min_avg_val_bn=req.min_avg_val_bn,
            require_vni_uptrend=req.require_vni_uptrend,
        )
        opt = VnStockOptimizer(bt)
        out = opt.run(
            df=df,
            buy_specs=req.buy_specs,
            sell_specs=req.sell_specs,
            timeframe=req.timeframe,
            min_trades=req.min_trades,
            max_mdd_abs=req.max_mdd_abs,
            combo_mode=req.combo_mode,
            sell_combo_mode=req.sell_combo_mode,
            cooldown_bars=req.cooldown_bars,
            vnindex_df=vni_df,
        )
        if out["results"]:
            b0 = out["results"][0]
            try:
                db_mgr.add_backtest_run(
                    module="vnstock",
                    exchange=ex,
                    symbol=sym,
                    timeframe=req.timeframe,
                    sizing_mode=req.sizing_mode,
                    cooldown_bars=req.cooldown_bars,
                    best_config_name=b0["config_name"],
                    best_roi_pct=b0["roi_pct"],
                    best_mdd_pct=b0["mdd_pct"],
                    best_score=b0["score"],
                    best_pf=b0["profit_factor"],
                    passed_count=out["passed_count"],
                    total_tested=out["total_tested"],
                    request_payload=req.model_dump(),
                )
            except Exception:
                pass
        return out

    @router.get("/api/vnstock/backtest-runs")
    def vn_backtest_runs():
        return {"runs": db_mgr.list_backtest_runs("vnstock", limit=20)}

    @router.post("/api/vnstock/analyze-top10")
    def vn_analyze_top10(req: VnAnalyzeTop10Req):
        return analyze_vn_top_configs(req.top_results, req.current_request)

    @router.post("/api/vnstock/export-excel")
    def vn_export_excel(req: VnExportExcelReq):
        out_path = base_dir / "data" / "exports" / f"MIS_CKVN_{req.symbol.upper()}_Top{req.top_n}.xlsx"
        export_vn_backtest_excel(out_path, req.symbol, req.timeframe, req.results, top_n=req.top_n)
        return FileResponse(path=str(out_path), filename=out_path.name)

    @router.get("/api/vnstock/presets")
    def vn_list_presets():
        return {"presets": db_mgr.list_presets("vnstock")}

    @router.post("/api/vnstock/presets")
    def vn_add_preset(req: VnPresetCreateReq):
        pid = db_mgr.add_preset(
            name=req.name,
            symbol=req.symbol.upper(),
            timeframe=req.timeframe,
            params=req.params,
            module="vnstock",
            exchange=req.exchange.lower(),
            roi_pct=req.roi_pct,
            mdd_pct=req.mdd_pct,
        )
        return {"ok": True, "id": pid}

    @router.delete("/api/vnstock/presets/{preset_id}")
    def vn_del_preset(preset_id: int):
        db_mgr.delete_preset(preset_id)
        return {"ok": True}

    @router.get("/api/vnstock/trackers")
    def vn_list_trackers():
        items = db_mgr.list_trackers("vnstock")
        for it in items:
            it["live_eval"] = _eval_vn_tracker_live(it)
            it["current_price"] = it["live_eval"].get("current_price")
        return {"trackers": items}

    @router.post("/api/vnstock/trackers")
    def vn_add_tracker(req: VnTrackerCreateReq):
        ex = fetcher.infer_exchange(req.symbol, req.exchange)
        tid = db_mgr.add_tracker(
            config_name=req.config_name,
            symbol=req.symbol.upper(),
            timeframe=req.timeframe,
            params=req.params,
            module="vnstock",
            exchange=ex,
            telegram_enabled=req.telegram_enabled,
        )
        return {"ok": True, "id": tid}

    @router.post("/api/vnstock/trackers/scan")
    def vn_scan_trackers():
        items = db_mgr.list_trackers("vnstock")
        token = db_mgr.get_setting("telegram_bot_token", "")
        chat_id = db_mgr.get_setting("telegram_chat_id", "")
        notifier = TelegramNotifier(token, chat_id)
        seen = set()
        for t in items:
            k = (t["exchange"], t["symbol"], t["timeframe"])
            if k not in seen:
                seen.add(k)
                try:
                    fetcher.sync_symbol(t["exchange"], t["symbol"], t["timeframe"], 365)
                except Exception:
                    pass
        alerts = 0
        out = []
        for t in db_mgr.list_trackers("vnstock"):
            ev = _eval_vn_tracker_live(t)
            st = ev["signal_state"]
            sent = False
            if st in ("TÍN HIỆU MUA", "TÍN HIỆU BÁN", "SẮP ĐẠT") and t.get("telegram_enabled") and notifier.is_configured():
                msg = (
                    f"<b>MIS Quant Lab [CKVN] — {st}</b>\n"
                    f"• Mã: {t['symbol']} ({t['timeframe'].upper()})\n"
                    f"• Cấu hình: {t['config_name']}\n"
                    f"• Giá: {ev.get('closed_price', 0):,.0f}đ • {ev['met_count']}/{ev['total_conds']} đk"
                )
                if ev.get("tplus_note"):
                    msg += f"\n• {ev['tplus_note']}"
                sent = bool(notifier.send_message(msg).get("ok"))
                if sent:
                    alerts += 1
            db_mgr.add_signal_log(
                tracker_id=t["id"],
                config_name=t["config_name"],
                symbol=t["symbol"],
                timeframe=t["timeframe"],
                event_type=st,
                price=ev.get("closed_price"),
                summary=f"{ev['met_count']}/{ev['total_conds']} đk • RSI {ev.get('rsi_14')}",
                module="vnstock",
                telegram_sent=sent,
            )
            t["live_eval"] = ev
            out.append(t)
        return {"ok": True, "scanned": len(out), "alerts_sent": alerts, "trackers": out}

    @router.post("/api/vnstock/trackers/{tracker_id}/confirm")
    def vn_confirm_tracker(tracker_id: int, req: VnTrackerConfirmReq):
        t = db_mgr.get_tracker(tracker_id)
        if not t:
            raise HTTPException(status_code=404, detail="Không tìm thấy cấu hình theo dõi.")
        params = dict(t.get("params") or {})
        now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        if req.action == "buy":
            params["user_position"] = {
                "state": "open",
                "entry_price": req.price,
                "shares": req.shares or 100,
                "entry_time": now_str,
            }
            db_mgr.update_tracker(tracker_id, {"params": params, "status": "Đang giữ cổ phiếu", "entry_price": req.price})
        else:
            params["user_position"] = {"state": "flat"}
            db_mgr.update_tracker(tracker_id, {"params": params, "status": "Đang chờ tín hiệu Mua", "entry_price": None})
        return {"ok": True}

    @router.delete("/api/vnstock/trackers/{tracker_id}")
    def vn_del_tracker(tracker_id: int):
        db_mgr.delete_tracker(tracker_id)
        return {"ok": True}

    @router.get("/api/vnstock/signal-logs")
    def vn_signal_logs():
        return {"logs": db_mgr.list_signal_logs("vnstock", limit=30)}

    @router.get("/api/vnstock/settings/macro-phase")
    def vn_get_macro_phase():
        vni_df = _load_vni_1d()
        vni_sum = None
        if not vni_df.empty and len(vni_df) >= 20:
            vc = float(vni_df["close"].iloc[-1])
            v_ema200 = float(compute_vnstock_indicator(vni_df, "EMA", {"period": 200}).iloc[-1])
            vni_sum = {
                "uptrend": vc > v_ema200,
                "vs_ema200_pct": round((vc / v_ema200 - 1.0) * 100.0, 1) if v_ema200 else 0.0,
            }
        return _evaluate_vn_macro_regime(vni_sum, auto_sync=True)

    @router.post("/api/vnstock/macro/sync")
    def vn_sync_macro():
        sync_live_macro_rates(db_mgr, force=True)
        return vn_get_macro_phase()

    @router.post("/api/vnstock/settings/macro-inputs")
    def vn_set_macro_inputs(payload: Dict[str, Any]):
        cur = _get_macro_inputs()
        for k in ["policy_rate", "interbank_on", "deposit_12m", "credit_growth", "pe_vnindex"]:
            if k in (payload or {}) and payload[k] is not None:
                cur[k] = float(payload[k])
        if "sbv_tightening" in (payload or {}):
            cur["sbv_tightening"] = bool(payload["sbv_tightening"])
        if payload.get("as_of"):
            cur["as_of"] = str(payload["as_of"])
        db_mgr.set_setting("vnstock_macro_inputs_json", json.dumps(cur, ensure_ascii=False))
        return vn_get_macro_phase()

    @router.get("/api/vnstock/settings/lab-config")
    def vn_get_lab_cfg():
        raw = db_mgr.get_setting("vnstock_lab_config_json", "")
        if not raw:
            return {"config": None}
        try:
            return {"config": json.loads(raw)}
        except Exception:
            return {"config": None}

    @router.post("/api/vnstock/settings/lab-config")
    def vn_save_lab_cfg(payload: Dict[str, Any]):
        cfg = payload.get("config", payload) if isinstance(payload, dict) else {}
        db_mgr.set_setting("vnstock_lab_config_json", json.dumps(cfg, ensure_ascii=False))
        return {"ok": True}

    @router.get("/api/vnstock/sectors-overview")
    def vn_sectors_overview():
        return {
            "sectors": VN_STRATEGIC_SECTORS,
            "symbol_sector_map": SYMBOL_SECTOR_MAP,
            "reviews": fund_screener.list_reviews(),
        }

    @router.post("/api/vnstock/scan-fundamentals")
    def vn_scan_fundamentals(payload: Dict[str, Any]):
        sym = str(payload.get("symbol") or "").strip().upper()
        sector_id = str(payload.get("sector_id") or "").strip()
        symbols_to_scan: List[str] = []
        if sym:
            symbols_to_scan = [sym]
        elif sector_id and sector_id != "all":
            for s in VN_STRATEGIC_SECTORS:
                if s["id"] == sector_id:
                    symbols_to_scan = list(s["leaders"])
                    break
        else:
            for s in VN_STRATEGIC_SECTORS:
                symbols_to_scan.extend(s["leaders"])

        from concurrent.futures import ThreadPoolExecutor
        wl_syms = {item["symbol"].upper() for item in db_mgr.list_symbols("vnstock")}

        force_live = bool(payload.get("force"))
        cache_first = not force_live

        def _analyze_one(s_code: str):
            ex = fetcher.infer_exchange(s_code, None)
            df_1d = candle_store.load_ohlcv("vnstock", ex, s_code, "1d")
            curr_p = float(df_1d.iloc[-1]["close"]) if not df_1d.empty else None
            item = fund_screener.analyze_symbol(s_code, current_price=curr_p, force=force_live, cache_first=cache_first)
            item["in_watchlist"] = s_code.upper() in wl_syms
            return item

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(_analyze_one, symbols_to_scan))
        results.sort(key=lambda x: x["total_score"], reverse=True)
        return {"ok": True, "count": len(results), "results": results}

    @router.post("/api/vnstock/export-fundamentals-excel")
    def vn_export_fundamentals_excel(payload: Dict[str, Any]):
        import openpyxl
        from openpyxl.styles import Font, PatternFill

        rows = payload.get("results") or []
        out_path = base_dir / "data" / "exports" / "MIS_CKVN_Nganh_PaybackTime.xlsx"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        wb = openpyxl.Workbook()

        ws1 = wb.active
        ws1.title = "Xếp hạng Đầu ngành"
        headers1 = [
            "Mã CP", "Ngành", "Giá", "P/E", "P/B", "ROE (%)", "Nợ/VCSH",
            "Sức khỏe", "Con hào (Moat)", "Sticker Price", "Giá MOS (50%)",
            "Payback (năm)", "Vùng giá mua", "Tổng điểm", "Xếp hạng"
        ]
        ws1.append(headers1)
        hdr_fill = PatternFill("solid", fgColor="0F172A")
        hdr_font = Font(bold=True, color="FFFFFF")
        for col_idx in range(1, len(headers1) + 1):
            c = ws1.cell(row=1, column=col_idx)
            c.fill = hdr_fill
            c.font = hdr_font

        for x in rows:
            ws1.append([
                x.get("symbol"),
                x.get("sector_name"),
                x.get("current_price"),
                x.get("pe"),
                x.get("pb"),
                x.get("roe"),
                "NH/CK" if x.get("is_financial") else x.get("debt_to_equity"),
                x.get("health_score"),
                x.get("moat_score"),
                x.get("sticker_price"),
                x.get("mos_price"),
                x.get("payback_years"),
                x.get("buy_zone_label"),
                x.get("total_score"),
                x.get("grade"),
            ])

        ws2 = wb.create_sheet("Hồ sơ Định tính")
        headers2 = ["Mã CP", "Ngành", "Loại Con hào", "Ban lãnh đạo (1-5)", "Động lực 1-3 năm", "Rủi ro chí mạng", "Ghi chú", "Cập nhật"]
        ws2.append(headers2)
        for col_idx in range(1, len(headers2) + 1):
            c = ws2.cell(row=1, column=col_idx)
            c.fill = hdr_fill
            c.font = hdr_font
        for x in rows:
            rv = x.get("review") or {}
            ws2.append([
                x.get("symbol"),
                x.get("sector_name"),
                rv.get("moat_type", ""),
                rv.get("management_score", ""),
                rv.get("catalysts_1_3y", ""),
                rv.get("risks_thesis_breaker", ""),
                rv.get("custom_note", ""),
                rv.get("updated_at", ""),
            ])

        wb.save(str(out_path))
        return FileResponse(path=str(out_path), filename=out_path.name)

    @router.post("/api/vnstock/company-review")
    def vn_save_company_review(payload: Dict[str, Any]):
        saved = fund_screener.save_review(payload)
        return {"ok": True, "review": saved}

    return router
