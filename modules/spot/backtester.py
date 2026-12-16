from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from core.indicators.registry import compute_indicator

DEFAULT_MIN_TRADES_BY_TF = {
    "1h": 25,
    "4h": 15,
    "1d": 6,
    "1w": 2,
    "1M": 1,
}


@dataclass
class RuleCondition:
    """
    Một điều kiện động trên chỉ báo.
    operator hỗ trợ: 'lt', 'gt', 'between', 'cross_above', 'cross_below', 'ema_cross_above', 'ema_gt'
    """
    side: str  # 'BUY' | 'SELL'
    indicator: str  # 'RSI', 'EMA', 'VOL_RATIO', 'MACD_HIST', 'MFI', 'BB_PCT'
    operator: str
    params: Dict[str, Any] = field(default_factory=dict)
    threshold: Optional[float] = None
    threshold_high: Optional[float] = None
    compare_params: Dict[str, Any] = field(default_factory=dict)  # dùng cho EMA nhanh vs EMA chậm
    label: str = ""


def _resolve_series(df: pd.DataFrame, cache: Dict[str, pd.Series], key: str, params: Dict) -> pd.Series:
    param_key = f"{key}_{sorted((params or {}).items())}"
    if param_key not in cache:
        cache[param_key] = compute_indicator(df, key, params)
    return cache[param_key]


def evaluate_condition_series(df: pd.DataFrame, cond: RuleCondition, cache: Dict[str, pd.Series]) -> pd.Series:
    s1 = _resolve_series(df, cache, cond.indicator, cond.params)
    op = cond.operator

    if op == "lt":
        return s1 < float(cond.threshold)
    if op == "gt":
        return s1 > float(cond.threshold)
    if op == "between":
        lo = float(cond.threshold)
        hi = float(cond.threshold_high)
        return (s1 >= lo) & (s1 <= hi)
    if op == "cross_above":
        thr = float(cond.threshold if cond.threshold is not None else 0.0)
        return (s1 > thr) & (s1.shift(1) <= thr)
    if op == "cross_below":
        thr = float(cond.threshold if cond.threshold is not None else 0.0)
        return (s1 < thr) & (s1.shift(1) >= thr)
    if op == "ema_gt":
        s2 = _resolve_series(df, cache, cond.indicator, cond.compare_params)
        return s1 > s2
    if op == "ema_cross_above":
        s2 = _resolve_series(df, cache, cond.indicator, cond.compare_params)
        return (s1 > s2) & (s1.shift(1) <= s2.shift(1))
    if op == "ema_cross_below":
        s2 = _resolve_series(df, cache, cond.indicator, cond.compare_params)
        return (s1 < s2) & (s1.shift(1) >= s2.shift(1))
    if op == "price_gt_ema":
        return df["close"].astype(float) > s1
    if op == "price_lt_ema":
        return df["close"].astype(float) < s1
    raise ValueError(f"Toán tử điều kiện không hỗ trợ: {op}")


BTC_HALVING_CYCLES = [
    {
        "id": 1, "name": "Chu kỳ 1 (2012–2016)", "start": "2012-11-28", "end": "2016-07-09", "color": "#64748b",
        "phases": [
            {"label": "1. Tăng trưởng (0–18T)", "short": "Tăng", "start": "2012-11-28", "end": "2014-05-28", "color": "#10b981"},
            {"label": "2. Downtrend (18–30T)", "short": "Down", "start": "2014-05-28", "end": "2015-05-28", "color": "#f43f5e"},
            {"label": "3. Tích lũy đáy (30–42T)", "short": "Tích lũy", "start": "2015-05-28", "end": "2016-01-09", "color": "#f59e0b"},
            {"label": "4. Tiền Halving (42–48T)", "short": "Tiền H", "start": "2016-01-09", "end": "2016-07-09", "color": "#38bdf8"},
        ],
    },
    {
        "id": 2, "name": "Chu kỳ 2 (2016–2020)", "start": "2016-07-09", "end": "2020-05-11", "color": "#38bdf8",
        "phases": [
            {"label": "1. Tăng trưởng (0–18T)", "short": "Tăng", "start": "2016-07-09", "end": "2018-01-09", "color": "#10b981"},
            {"label": "2. Downtrend (18–30T)", "short": "Down", "start": "2018-01-09", "end": "2019-01-09", "color": "#f43f5e"},
            {"label": "3. Tích lũy đáy (30–42T)", "short": "Tích lũy", "start": "2019-01-09", "end": "2019-11-11", "color": "#f59e0b"},
            {"label": "4. Tiền Halving (42–48T)", "short": "Tiền H", "start": "2019-11-11", "end": "2020-05-11", "color": "#38bdf8"},
        ],
    },
    {
        "id": 3, "name": "Chu kỳ 3 (2020–2024)", "start": "2020-05-11", "end": "2024-04-20", "color": "#a855f7",
        "phases": [
            {"label": "1. Tăng trưởng (0–18T)", "short": "Tăng", "start": "2020-05-11", "end": "2021-11-11", "color": "#10b981"},
            {"label": "2. Downtrend (18–30T)", "short": "Down", "start": "2021-11-11", "end": "2022-11-11", "color": "#f43f5e"},
            {"label": "3. Tích lũy đáy (30–42T)", "short": "Tích lũy", "start": "2022-11-11", "end": "2023-10-20", "color": "#f59e0b"},
            {"label": "4. Tiền Halving (42–48T)", "short": "Tiền H", "start": "2023-10-20", "end": "2024-04-20", "color": "#38bdf8"},
        ],
    },
    {
        "id": 4, "name": "Chu kỳ 4 (2024–2028)", "start": "2024-04-20", "end": "2028-04-20", "color": "#10b981",
        "phases": [
            {"label": "1. Tăng trưởng (0–18T)", "short": "Tăng", "start": "2024-04-20", "end": "2025-10-20", "color": "#10b981"},
            {"label": "2. Downtrend (18–30T)", "short": "Down", "start": "2025-10-20", "end": "2026-10-20", "color": "#f43f5e"},
            {"label": "3. Tích lũy đáy (30–42T)", "short": "Tích lũy", "start": "2026-10-20", "end": "2027-10-20", "color": "#f59e0b"},
            {"label": "4. Tiền Halving (42–48T)", "short": "Tiền H", "start": "2027-10-20", "end": "2028-04-20", "color": "#38bdf8"},
        ],
    },
]


def compute_cycle_stats(
    df: pd.DataFrame,
    times: List[str],
    equity_curve: List[float],
    initial_capital: float,
) -> List[Dict[str, Any]]:
    if len(df) < 2 or len(equity_curve) < 2:
        return []
    # times has len(df) entries; equity_curve has len(df) entries
    date_strs = [str(t)[:10] for t in times]
    closes = df["close"].to_numpy(dtype=float)
    results = []
    for cyc in BTC_HALVING_CYCLES:
        idxs = [i for i, d in enumerate(date_strs) if cyc["start"] <= d < cyc["end"]]
        if len(idxs) < 2:
            results.append({
                "id": cyc["id"],
                "name": cyc["name"],
                "range": f"{cyc['start']} → {cyc['end']}",
                "color": cyc["color"],
                "in_range": False,
                "phase": "Ngoài vùng test",
                "strategy_roi_pct": None,
                "mdd_pct": None,
                "bnh_roi_pct": None,
            })
            continue
        i0, i1 = idxs[0], idxs[-1]
        eq_slice = pd.Series([equity_curve[i] for i in idxs], dtype=float)
        eq0 = float(eq_slice.iloc[0]) if float(eq_slice.iloc[0]) > 0 else initial_capital
        eq1 = float(eq_slice.iloc[-1])
        strat_roi = (eq1 / eq0 - 1.0) * 100.0
        peak_s = eq_slice.cummax()
        dd_s = (eq_slice - peak_s) / peak_s * 100.0
        cyc_mdd = float(dd_s.min()) if not dd_s.empty else 0.0

        c0 = float(closes[i0]) if float(closes[i0]) > 0 else 1.0
        c1 = float(closes[i1])
        bnh_roi = (c1 / c0 - 1.0) * 100.0

        if bnh_roi >= 25.0:
            phase = "Tăng trưởng"
        elif bnh_roi <= -15.0:
            phase = "Downtrend"
        else:
            phase = "Tích lũy / Đi ngang"

        phase_rows = []
        for ph in cyc.get("phases", []):
            p_idxs = [i for i, d in enumerate(date_strs) if ph["start"] <= d < ph["end"]]
            if len(p_idxs) < 2:
                continue
            pi0, pi1 = p_idxs[0], p_idxs[-1]
            p_eq = pd.Series([equity_curve[i] for i in p_idxs], dtype=float)
            pe0 = float(p_eq.iloc[0]) if float(p_eq.iloc[0]) > 0 else initial_capital
            pe1 = float(p_eq.iloc[-1])
            p_strat_roi = (pe1 / pe0 - 1.0) * 100.0
            p_peak = p_eq.cummax()
            p_mdd = float(((p_eq - p_peak) / p_peak * 100.0).min()) if not p_eq.empty else 0.0
            pc0 = float(closes[pi0]) if float(closes[pi0]) > 0 else 1.0
            pc1 = float(closes[pi1])
            p_bnh_roi = (pc1 / pc0 - 1.0) * 100.0
            phase_rows.append({
                "label": ph["label"],
                "short": ph["short"],
                "color": ph["color"],
                "start_date": date_strs[pi0],
                "end_date": date_strs[pi1],
                "range": f"{date_strs[pi0]} → {date_strs[pi1]}",
                "start_price": round(pc0, 2),
                "end_price": round(pc1, 2),
                "start_equity": round(pe0, 2),
                "end_equity": round(pe1, 2),
                "strategy_roi_pct": round(p_strat_roi, 2),
                "mdd_pct": round(p_mdd, 2),
                "bnh_roi_pct": round(p_bnh_roi, 2),
            })

        results.append({
            "id": cyc["id"],
            "name": cyc["name"],
            "range": f"{date_strs[i0]} → {date_strs[i1]}",
            "color": cyc["color"],
            "in_range": True,
            "phase": phase,
            "start_equity": round(eq0, 2),
            "end_equity": round(eq1, 2),
            "strategy_roi_pct": round(strat_roi, 2),
            "mdd_pct": round(cyc_mdd, 2),
            "bnh_roi_pct": round(bnh_roi, 2),
            "start_date": date_strs[i0],
            "end_date": date_strs[i1],
            "phases": phase_rows,
        })
    return results


def compute_buy_and_hold(df: pd.DataFrame, fee_rate: float = 0.001) -> Dict[str, Any]:
    if len(df) < 2:
        return {"roi_pct": 0.0, "mdd_pct": 0.0, "start_price": 0.0, "end_price": 0.0, "start_time": "", "end_time": ""}
    raw_start = float(df["open"].iloc[1])
    raw_end = float(df["close"].iloc[-1])
    entry_p = raw_start * (1.0 + fee_rate)
    closes = df["close"].iloc[1:].astype(float)
    equity = (closes / entry_p) * (1.0 - fee_rate)
    peak = equity.cummax()
    dd = (equity - peak) / peak * 100.0
    roi = (float(equity.iloc[-1]) - 1.0) * 100.0
    mdd = float(dd.min()) if not dd.empty else 0.0
    if "datetime_vn" in df.columns:
        start_time = str(df["datetime_vn"].iloc[1])
        end_time = str(df["datetime_vn"].iloc[-1])
    elif "timestamp" in df.columns:
        start_time = str(df["timestamp"].iloc[1])
        end_time = str(df["timestamp"].iloc[-1])
    else:
        start_time = ""
        end_time = ""
    return {
        "roi_pct": round(roi, 2),
        "mdd_pct": round(mdd, 2),
        "start_price": round(raw_start, 4),
        "end_price": round(raw_end, 4),
        "start_time": start_time,
        "end_time": end_time,
    }


class SpotBacktester:
    """
    Lõi Backtest Crypto Spot:
    - Không nhìn trộm tương lai (Look-ahead Bias free): Tín hiệu đóng nến t -> Khớp ở giá mở cửa nến t+1.
    - Hỗ trợ Stop Loss cố định, Take Profit cố định, và Trailing Stop theo ATR.
    - Chấm điểm thích ứng theo khung thời gian (1H/4H vs 1D/1W/1M).
    """

    def __init__(
        self,
        initial_capital: float = 10000.0,
        fee_pct: float = 0.1,
        slippage_pct: float = 0.02,
        sizing_mode: str = "compound_100",
        fixed_order_usd: float = 10000.0,
        position_pct: float = 50.0,
        max_order_usd: float = 50000.0,
    ):
        self.initial_capital = float(initial_capital)
        self.total_cost_rate = (float(fee_pct) + float(slippage_pct)) / 100.0
        self.sizing_mode = sizing_mode or "compound_100"
        self.fixed_order_usd = float(fixed_order_usd or initial_capital)
        self.position_pct = float(position_pct or 50.0)
        self.max_order_usd = float(max_order_usd or 0.0)

    def get_sizing_label(self) -> str:
        if self.sizing_mode == "fixed_amount":
            return f"Vốn cố định ${self.fixed_order_usd:,.0f}/lệnh"
        if self.sizing_mode == "pct_or_cap":
            cap_txt = f", Trần ${self.max_order_usd:,.0f}" if self.max_order_usd > 0 else ""
            return f"Đi {self.position_pct:g}% NAV{cap_txt}"
        if self.sizing_mode == "adaptive_cycle":
            return "Thích ứng Chu kỳ (Pha 2: 30% / Pha tăng: 100%)"
        return "Lãi kép 100% NAV" 

    def prepare_env(self, df: pd.DataFrame) -> Dict[str, Any]:
        opens = df["open"].to_numpy(dtype=float)
        highs = df["high"].to_numpy(dtype=float)
        lows = df["low"].to_numpy(dtype=float)
        closes = df["close"].to_numpy(dtype=float)
        times = df["datetime_vn"].astype(str).tolist() if "datetime_vn" in df.columns else [str(i) for i in range(len(df))]
        bnh = compute_buy_and_hold(df, fee_rate=self.total_cost_rate)
        bnh_base = float(opens[1]) * (1.0 + self.total_cost_rate) if len(df) > 1 else float(closes[0])
        if bnh_base > 0 and len(df) > 1:
            bnh_tail = self.initial_capital * (closes[1:] / bnh_base) * (1.0 - self.total_cost_rate)
            bnh_eq = [self.initial_capital] + bnh_tail.tolist()
        else:
            bnh_eq = [self.initial_capital] * len(df)
        step_ds = max(1, len(df) // 240)
        ds_indices = list(range(0, len(df), step_ds))
        if ds_indices[-1] != len(df) - 1:
            ds_indices.append(len(df) - 1)
        p2_ranges = [
            ph["start"] + "|" + ph["end"]
            for cyc in BTC_HALVING_CYCLES
            for ph in cyc["phases"]
            if "Downtrend" in ph["label"]
        ]
        p2_bounds = [tuple(x.split("|")) for x in p2_ranges]
        is_downtrend = []
        for t_str in times:
            d10 = t_str[:10]
            is_downtrend.append(any(s_d <= d10 <= e_d for s_d, e_d in p2_bounds))
        return {
            "opens": opens,
            "highs": highs,
            "lows": lows,
            "closes": closes,
            "times": times,
            "bnh": bnh,
            "bnh_eq": bnh_eq,
            "ds_indices": ds_indices,
            "is_downtrend": is_downtrend,
        }

    def run(
        self,
        df: pd.DataFrame,
        buy_conditions: List[RuleCondition],
        sell_conditions: List[RuleCondition],
        timeframe: str = "4h",
        stop_loss_pct: Optional[float] = 4.0,
        take_profit_pct: Optional[float] = None,
        trailing_atr_mult: Optional[float] = 2.0,
        trailing_pct: Optional[float] = None,
        tp_tiers: Optional[List[Dict[str, float]]] = None,
        config_name: str = "Custom Spot Config",
        precomputed_cache: Optional[Dict[str, pd.Series]] = None,
        precomputed_env: Optional[Dict[str, Any]] = None,
        include_extras: bool = True,
        cooldown_bars: int = 0,
    ) -> Dict[str, Any]:
        if df is None or len(df) < 30:
            raise ValueError("Cần tối thiểu 30 cây nến để chạy backtest.")

        cache = precomputed_cache if precomputed_cache is not None else {}

        # Tính trước mặt nạ tín hiệu Mua & Bán trên từng cây nến đóng cửa
        if buy_conditions:
            buy_mask = pd.Series(True, index=df.index)
            for c in buy_conditions:
                buy_mask &= evaluate_condition_series(df, c, cache)
        else:
            buy_mask = pd.Series(False, index=df.index)

        if sell_conditions:
            sell_mask = pd.Series(False, index=df.index)
            for c in sell_conditions:
                sell_mask |= evaluate_condition_series(df, c, cache)
        else:
            sell_mask = pd.Series(False, index=df.index)

        atr_series = _resolve_series(df, cache, "ATR", {"period": 14}) if trailing_atr_mult else None

        env = precomputed_env if precomputed_env is not None else self.prepare_env(df)
        opens = env["opens"]
        highs = env["highs"]
        lows = env["lows"]
        closes = env["closes"]
        times = env["times"]
        buy_arr = buy_mask.to_numpy(dtype=bool)
        sell_arr = sell_mask.to_numpy(dtype=bool)
        atr_arr = atr_series.to_numpy(dtype=float) if atr_series is not None else None

        cash = self.initial_capital
        qty = 0.0
        initial_qty = 0.0
        in_pos = False
        entry_price = 0.0
        entry_time = ""
        entry_reason = ""
        highest_since_entry = 0.0
        trade_min_low = 0.0
        trade_max_high = 0.0
        trailing_stop_price = 0.0
        last_exit_bar = -999999
        is_downtrend = env.get("is_downtrend") or [False] * len(df)
        tp_hit_flags: List[bool] = []
        sorted_tiers = sorted(tp_tiers or [], key=lambda t: float(t.get("target_pct", 0)))

        trades: List[Dict[str, Any]] = []
        equity_curve: List[float] = [cash]

        # Duyệt từ nến i = 1 (tín hiệu lấy từ nến i - 1 để khớp tại Open nến i)
        for i in range(1, len(df)):
            if in_pos:
                prev_min_low = trade_min_low
                prev_max_high = trade_max_high
                sl_price = entry_price * (1.0 - stop_loss_pct / 100.0) if stop_loss_pct else 0.0
                pct_trail_price = highest_since_entry * (1.0 - trailing_pct / 100.0) if trailing_pct else 0.0
                active_stop = max(sl_price, trailing_stop_price if trailing_atr_mult else 0.0, pct_trail_price)
                tp_price = entry_price * (1.0 + take_profit_pct / 100.0) if take_profit_pct else float("inf")

                # 1a. Kiểm tra Chốt lời từng phần (TP1, TP2...) trước nếu giá chạm đỉnh
                if sorted_tiers and in_pos:
                    for t_idx, tier in enumerate(sorted_tiers):
                        if tp_hit_flags[t_idx] or qty <= 1e-12:
                            continue
                        t_pct = float(tier.get("target_pct", 0))
                        v_pct = float(tier.get("volume_pct", 0))
                        if t_pct <= 0 or v_pct <= 0:
                            continue
                        tier_price = entry_price * (1.0 + t_pct / 100.0)
                        if highs[i] >= tier_price:
                            raw_tp = max(opens[i], tier_price)
                            fill_tp = raw_tp * (1.0 - self.total_cost_rate)
                            sell_qty = min(qty, initial_qty * (v_pct / 100.0))
                            if sell_qty > 1e-12:
                                proceeds = sell_qty * fill_tp
                                pnl_usd = proceeds - sell_qty * entry_price
                                pnl_pct = (fill_tp / entry_price - 1.0) * 100.0
                                cash += proceeds
                                qty -= sell_qty
                                tp_hit_flags[t_idx] = True
                                trades.append(
                                    {
                                        "entry_time": entry_time,
                                        "entry_price": round(entry_price, 4),
                                        "exit_time": times[i],
                                        "exit_price": round(fill_tp, 4),
                                        "pnl_usd": round(pnl_usd, 2),
                                        "pnl_pct": round(pnl_pct, 2),
                                        "mae_pct": round(min(0.0, (trade_min_low / entry_price - 1.0) * 100.0), 2),
                                        "mfe_pct": round(max(0.0, (trade_max_high / entry_price - 1.0) * 100.0), 2),
                                        "entry_reason": entry_reason,
                                        "exit_reason": f"Chốt TP{t_idx + 1} (+{t_pct}%, {v_pct}% KL)",
                                    }
                                )
                                if qty <= 1e-12:
                                    qty = 0.0
                                    in_pos = False
                                    last_exit_bar = i
                                    break

                if in_pos:
                    exit_price = None
                    exit_reason = ""

                    eff_min_low = min(prev_min_low, lows[i])
                    eff_max_high = max(prev_max_high, highs[i])
                    if active_stop > 0.0 and lows[i] <= active_stop:
                        raw_exit = min(opens[i], active_stop)
                        exit_price = raw_exit * (1.0 - self.total_cost_rate)
                        eff_min_low = min(prev_min_low, max(lows[i], raw_exit))
                        eff_max_high = max(prev_max_high, opens[i])
                        if trailing_pct and pct_trail_price >= sl_price and pct_trail_price >= (trailing_stop_price if trailing_atr_mult else 0.0):
                            exit_reason = f"Chạm Trailing Stop (-{trailing_pct}% từ đỉnh)"
                        elif trailing_atr_mult and trailing_stop_price >= sl_price:
                            exit_reason = f"Chạm Trailing Stop ({trailing_atr_mult}xATR)"
                        else:
                            exit_reason = f"Chạm Stop Loss (-{stop_loss_pct}%)"
                    elif highs[i] >= tp_price:
                        raw_exit = max(opens[i], tp_price)
                        exit_price = raw_exit * (1.0 - self.total_cost_rate)
                        eff_min_low = min(prev_min_low, opens[i])
                        eff_max_high = max(prev_max_high, min(highs[i], raw_exit))
                        exit_reason = f"Đạt Take Profit (+{take_profit_pct}%)"
                    elif sell_arr[i - 1]:
                        exit_price = opens[i] * (1.0 - self.total_cost_rate)
                        eff_min_low = min(prev_min_low, opens[i])
                        eff_max_high = max(prev_max_high, opens[i])
                        exit_reason = "Tín hiệu Bán từ bộ chỉ báo ở nến trước"

                    if exit_price is not None:
                        proceeds = qty * exit_price
                        cost_basis = qty * entry_price
                        pnl_usd = proceeds - cost_basis
                        pnl_pct = (exit_price / entry_price - 1.0) * 100.0
                        cash += proceeds
                        trades.append(
                            {
                                "entry_time": entry_time,
                                "entry_price": round(entry_price, 4),
                                "exit_time": times[i],
                                "exit_price": round(exit_price, 4),
                                "pnl_usd": round(pnl_usd, 2),
                                "pnl_pct": round(pnl_pct, 2),
                                "mae_pct": round(min(0.0, (eff_min_low / entry_price - 1.0) * 100.0), 2),
                                "mfe_pct": round(max(0.0, (eff_max_high / entry_price - 1.0) * 100.0), 2),
                                "entry_reason": entry_reason,
                                "exit_reason": exit_reason,
                            }
                        )
                        qty = 0.0
                        in_pos = False
                        last_exit_bar = i
                    else:
                        trade_min_low = eff_min_low
                        trade_max_high = eff_max_high
                        if closes[i] > highest_since_entry:
                            highest_since_entry = closes[i]
                        if trailing_atr_mult and atr_arr is not None:
                            new_ts = highest_since_entry - trailing_atr_mult * atr_arr[i]
                            if new_ts > trailing_stop_price:
                                trailing_stop_price = new_ts

            else:
                if buy_arr[i - 1] and cash > 0 and (cooldown_bars <= 0 or (i - last_exit_bar) >= cooldown_bars):
                    exec_price = opens[i] * (1.0 + self.total_cost_rate)
                    if self.sizing_mode == "fixed_amount":
                        invest_usd = min(cash, max(0.0, self.fixed_order_usd))
                    elif self.sizing_mode == "pct_or_cap":
                        target_usd = cash * (max(1.0, min(100.0, self.position_pct)) / 100.0)
                        if self.max_order_usd > 0:
                            target_usd = min(target_usd, self.max_order_usd)
                        invest_usd = min(cash, target_usd)
                    elif self.sizing_mode == "adaptive_cycle":
                        pct_ratio = 0.30 if (i < len(is_downtrend) and is_downtrend[i]) else 1.0
                        invest_usd = cash * pct_ratio
                    else:
                        invest_usd = cash
                    if invest_usd > 1e-6:
                        qty = invest_usd / exec_price
                        initial_qty = qty
                        entry_price = exec_price
                        entry_time = times[i]
                        entry_reason = " & ".join(
                            [c.label or f"{c.indicator}({c.operator})" for c in buy_conditions]
                        )
                        cash -= invest_usd
                        in_pos = True
                        tp_hit_flags = [False] * len(sorted_tiers)
                        highest_since_entry = closes[i]
                        trade_min_low = lows[i]
                        trade_max_high = highs[i]
                        trailing_stop_price = (
                            (highest_since_entry - trailing_atr_mult * atr_arr[i])
                            if (trailing_atr_mult and atr_arr is not None)
                            else 0.0
                        )

            mark_equity = cash + (qty * closes[i] * (1.0 - self.total_cost_rate) if in_pos else 0.0)
            equity_curve.append(mark_equity)

        # Đóng vị thế mở ở cuối kỳ để thống kê PnL tạm tính (hoặc giữ trạng thái)
        open_position = None
        if in_pos:
            unrealized_price = closes[-1] * (1.0 - self.total_cost_rate)
            unrealized_pnl_pct = (unrealized_price / entry_price - 1.0) * 100.0
            open_position = {
                "entry_time": entry_time,
                "entry_price": round(entry_price, 4),
                "current_time": times[-1],
                "current_price": round(closes[-1], 4),
                "unrealized_pnl_pct": round(unrealized_pnl_pct, 2),
                "mae_pct": round(min(0.0, (trade_min_low / entry_price - 1.0) * 100.0), 2),
                "mfe_pct": round(max(0.0, (trade_max_high / entry_price - 1.0) * 100.0), 2),
                "entry_reason": entry_reason,
            }

        eq_series = pd.Series(equity_curve, dtype=float)
        peak_series = eq_series.cummax()
        dd_series = (eq_series - peak_series) / peak_series * 100.0
        mdd_pct = round(float(dd_series.min()), 2)
        final_equity = float(eq_series.iloc[-1])
        roi_pct = round((final_equity / self.initial_capital - 1.0) * 100.0, 2)

        win_trades = [t for t in trades if t["pnl_usd"] > 0]
        loss_trades = [t for t in trades if t["pnl_usd"] <= 0]
        gross_profit = sum(t["pnl_usd"] for t in win_trades)
        gross_loss = abs(sum(t["pnl_usd"] for t in loss_trades))
        profit_factor = round(gross_profit / gross_loss, 2) if gross_loss > 0 else (9.99 if gross_profit > 0 else 0.0)
        total_closed = len(trades)
        winrate_pct = round((len(win_trades) / total_closed) * 100.0, 1) if total_closed > 0 else 0.0

        bnh = env["bnh"]
        score, eval_notes = self._score_strategy(
            roi_pct=roi_pct,
            mdd_pct=mdd_pct,
            profit_factor=profit_factor,
            winrate_pct=winrate_pct,
            total_trades=total_closed + (1 if open_position else 0),
            timeframe=timeframe,
            bar_count=len(df),
            bnh=bnh,
        )

        if include_extras:
            bnh_eq = env["bnh_eq"]
            ds_indices = env["ds_indices"]
            equity_points = [
                {
                    "time": str(times[idx_k])[:10],
                    "equity": round(float(equity_curve[idx_k]), 2),
                    "bnh_equity": round(float(bnh_eq[idx_k]), 2),
                    "price": round(float(closes[idx_k]), 2),
                }
                for idx_k in ds_indices
            ]
            cycle_stats = compute_cycle_stats(df, times, equity_curve, self.initial_capital)
        else:
            equity_points = []
            cycle_stats = []

        return {
            "config_name": config_name,
            "timeframe": timeframe,
            "bars_tested": len(df),
            "initial_capital": round(self.initial_capital, 2),
            "sizing_label": self.get_sizing_label(),
            "peak_equity": round(float(eq_series.max()), 2),
            "roi_pct": roi_pct,
            "mdd_pct": mdd_pct,
            "final_equity": round(final_equity, 2),
            "buy_hold_roi_pct": bnh["roi_pct"],
            "buy_hold_mdd_pct": bnh["mdd_pct"],
            "buy_hold_start_price": bnh["start_price"],
            "buy_hold_end_price": bnh["end_price"],
            "buy_hold_start_time": bnh["start_time"],
            "buy_hold_end_time": bnh["end_time"],
            "total_trades": total_closed,
            "win_count": len(win_trades),
            "loss_count": len(loss_trades),
            "winrate_pct": winrate_pct,
            "win_max_mae_pct": round(min([t["mae_pct"] for t in win_trades], default=0.0), 2),
            "avg_mae_pct": round(sum(t["mae_pct"] for t in trades) / len(trades), 2) if trades else 0.0,
            "avg_mfe_pct": round(sum(t["mfe_pct"] for t in trades) / len(trades), 2) if trades else 0.0,
            "profit_factor": profit_factor,
            "score": score,
            "eval_notes": eval_notes,
            "open_position": open_position,
            "trades": trades,
            "equity_points": equity_points,
            "cycle_stats": cycle_stats,
        }

    def _score_strategy(
        self,
        roi_pct: float,
        mdd_pct: float,
        profit_factor: float,
        winrate_pct: float,
        total_trades: int,
        timeframe: str,
        bar_count: int,
        bnh: Dict[str, float],
    ) -> Tuple[float, List[str]]:
        notes: List[str] = []
        min_req = DEFAULT_MIN_TRADES_BY_TF.get(timeframe, 10)
        if bar_count < 120 and timeframe in ("1h", "4h"):
            min_req = max(3, min_req // 3)
            notes.append("Dữ liệu ngắn: Đã tự động hạ ngưỡng số lệnh tối thiểu.")

        if total_trades == 0:
            return 0.0, ["0 lệnh khớp trong giai đoạn test (điều kiện quá chặt)."]

        is_macro_tf = timeframe in ("1w", "1M") or (timeframe == "1d" and total_trades <= 8)
        mdd_abs = max(1.0, abs(mdd_pct))
        bnh_mdd_abs = max(1.0, abs(bnh["mdd_pct"]))

        if is_macro_tf:
            # Đánh giá khung lớn: Cân giữa Capture Ratio và Mức độ né sập MDD so với Buy & Hold
            mdd_save = max(0.0, (bnh_mdd_abs - mdd_abs) / bnh_mdd_abs) * 40.0
            capture = (roi_pct / max(10.0, bnh["roi_pct"])) * 40.0 if bnh["roi_pct"] > 0 else (20.0 if roi_pct > 0 else 0.0)
            pf_pts = min(20.0, profit_factor * 6.0)
            score = max(0.0, min(100.0, round(mdd_save + capture + pf_pts, 1)))
            notes.append(f"Chế độ Sóng lớn ({timeframe}): Đối chiếu trực tiếp với Buy & Hold (ROI {bnh['roi_pct']}%, MDD {bnh['mdd_pct']}%).")
            if mdd_abs < bnh_mdd_abs * 0.6:
                notes.append("Điểm mạnh: Giảm được trên 40% mức sụt giảm tài khoản so với giữ nguyên.")
        else:
            calmar_pts = min(35.0, max(0.0, (roi_pct / mdd_abs) * 5.0))
            pf_pts = min(30.0, max(0.0, (profit_factor - 1.0) * 20.0))
            wr_pts = min(20.0, winrate_pct * 0.3)
            sample_pts = 15.0 if total_trades >= min_req else (total_trades / min_req) * 15.0
            score = max(0.0, min(100.0, round(calmar_pts + pf_pts + wr_pts + sample_pts, 1)))
            if total_trades < min_req:
                notes.append(f"Cảnh báo mẫu ít: Mới có {total_trades}/{min_req} lệnh chuẩn của khung {timeframe}.")
            if profit_factor >= 1.5 and mdd_abs <= 20.0:
                notes.append("Cân bằng tốt giữa Lãi/Lỗ (PF >= 1.5) và kiểm soát sụt giảm vốn (MDD <= 20%).")

        return score, notes

    def inspect_current_signal(
        self,
        df: pd.DataFrame,
        buy_conditions: List[RuleCondition],
    ) -> Dict[str, Any]:
        """Kiểm tra tại cây nến đóng cửa mới nhất xem đang đạt bao nhiêu điều kiện và chờ tín hiệu gì."""
        cache: Dict[str, pd.Series] = {}
        checklist = []
        passed = 0
        for c in buy_conditions:
            series_ok = evaluate_condition_series(df, c, cache)
            val_series = _resolve_series(df, cache, c.indicator, c.params)
            is_ok = bool(series_ok.iloc[-1])
            current_val = round(float(val_series.iloc[-1]), 2)
            if is_ok:
                passed += 1
            checklist.append(
                {
                    "label": c.label or f"{c.indicator} ({c.operator})",
                    "indicator": c.indicator,
                    "current_value": current_val,
                    "passed": is_ok,
                    "status_text": "Đạt" if is_ok else "Đang chờ",
                }
            )
        return {
            "latest_candle_vn": str(df["datetime_vn"].iloc[-1]) if "datetime_vn" in df.columns else str(len(df) - 1),
            "latest_close": round(float(df["close"].iloc[-1]), 4),
            "passed_count": passed,
            "total_conditions": len(buy_conditions),
            "ready_to_buy": passed == len(buy_conditions) and len(buy_conditions) > 0,
            "checklist": checklist,
        }
