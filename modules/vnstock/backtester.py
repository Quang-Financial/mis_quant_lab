from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from modules.vnstock.indicators import compute_vnstock_indicator

DEFAULT_VN_MIN_TRADES_BY_TF = {
    "1h": 15,
    "1d": 5,
    "1w": 2,
}

EXCHANGE_FLOOR_LIMIT = {
    "hose": 7.0,
    "hnx": 10.0,
    "upcom": 15.0,
}

VNINDEX_MARKET_REGIMES = [
    {"id": 1, "label": "1. Sóng tăng 2017–04/2018", "short": "Tăng 17-18", "start": "2017-01-01", "end": "2018-04-10", "color": "#10b981"},
    {"id": 2, "label": "2. Điều chỉnh & Tích lũy 2018–03/2020", "short": "Giảm 18-20", "start": "2018-04-10", "end": "2020-03-31", "color": "#f43f5e"},
    {"id": 3, "label": "3. Siêu sóng Covid 2020–04/2022", "short": "Sóng 20-22", "start": "2020-03-31", "end": "2022-04-08", "color": "#10b981"},
    {"id": 4, "label": "4. Downtrend Trái phiếu 2022–11/2022", "short": "Down 2022", "start": "2022-04-08", "end": "2022-11-16", "color": "#f43f5e"},
    {"id": 5, "label": "5. Tạo đáy & Hồi phục 2023", "short": "Đáy 2023", "start": "2022-11-16", "end": "2023-12-31", "color": "#f59e0b"},
    {"id": 6, "label": "6. Tích lũy & Sóng mới 2024–Nay", "short": "2024–Nay", "start": "2024-01-01", "end": "2028-12-31", "color": "#38bdf8"},
]


@dataclass
class VnRuleCondition:
    side: str  # 'BUY' | 'SELL'
    indicator: str
    operator: str
    params: Dict[str, Any] = field(default_factory=dict)
    threshold: Optional[float] = None
    threshold_high: Optional[float] = None
    compare_params: Dict[str, Any] = field(default_factory=dict)
    label: str = ""


def _resolve_vn_series(
    df: pd.DataFrame,
    cache: Dict[str, pd.Series],
    key: str,
    params: Dict,
    vnindex_df: Optional[pd.DataFrame] = None,
) -> pd.Series:
    param_key = f"{key}_{sorted((params or {}).items())}"
    if param_key not in cache:
        cache[param_key] = compute_vnstock_indicator(df, key, params, vnindex_df=vnindex_df)
    return cache[param_key]


def evaluate_vn_condition_series(
    df: pd.DataFrame,
    cond: VnRuleCondition,
    cache: Dict[str, pd.Series],
    vnindex_df: Optional[pd.DataFrame] = None,
) -> pd.Series:
    s1 = _resolve_vn_series(df, cache, cond.indicator, cond.params, vnindex_df=vnindex_df)
    op = cond.operator

    if op == "lt":
        return s1 < float(cond.threshold)
    if op == "gt":
        return s1 > float(cond.threshold)
    if op == "between":
        return (s1 >= float(cond.threshold)) & (s1 <= float(cond.threshold_high))
    if op == "cross_above":
        thr = float(cond.threshold if cond.threshold is not None else 0.0)
        return (s1 > thr) & (s1.shift(1) <= thr)
    if op == "cross_below":
        thr = float(cond.threshold if cond.threshold is not None else 0.0)
        return (s1 < thr) & (s1.shift(1) >= thr)
    if op == "ema_gt":
        s2 = _resolve_vn_series(df, cache, cond.indicator, cond.compare_params, vnindex_df=vnindex_df)
        return s1 > s2
    if op == "ema_cross_above":
        s2 = _resolve_vn_series(df, cache, cond.indicator, cond.compare_params, vnindex_df=vnindex_df)
        return (s1 > s2) & (s1.shift(1) <= s2.shift(1))
    if op == "ema_cross_below":
        s2 = _resolve_vn_series(df, cache, cond.indicator, cond.compare_params, vnindex_df=vnindex_df)
        return (s1 < s2) & (s1.shift(1) >= s2.shift(1))
    if op == "price_gt_ema":
        return df["close"].astype(float) > s1
    if op == "price_lt_ema":
        return df["close"].astype(float) < s1
    raise ValueError(f"Toán tử điều kiện CKVN không hỗ trợ: {op}")


def compute_vnindex_regimes(
    df: pd.DataFrame,
    times: List[str],
    equity_curve: List[float],
) -> List[Dict[str, Any]]:
    if len(df) < 2 or len(equity_curve) < 2:
        return []
    date_strs = [str(t)[:10] for t in times]
    closes = df["close"].astype(float).tolist()
    out: List[Dict[str, Any]] = []

    for reg in VNINDEX_MARKET_REGIMES:
        idxs = [i for i, d in enumerate(date_strs) if reg["start"] <= d < reg["end"]]
        if len(idxs) < 2:
            continue
        i0, i1 = idxs[0], idxs[-1]
        eq_slice = pd.Series([equity_curve[i] for i in idxs], dtype=float)
        eq_start = float(eq_slice.iloc[0])
        eq_end = float(eq_slice.iloc[-1])
        strat_roi = ((eq_end / eq_start) - 1.0) * 100.0 if eq_start > 0 else 0.0
        bnh_roi = ((closes[i1] / closes[i0]) - 1.0) * 100.0 if closes[i0] > 0 else 0.0
        roll_max = eq_slice.cummax()
        mdd = float(((eq_slice - roll_max) / roll_max.replace(0.0, np.nan)).min() * 100.0) if not eq_slice.empty else 0.0
        out.append({
            "id": reg["id"],
            "name": reg["label"],
            "short": reg["short"],
            "color": reg["color"],
            "start_date": date_strs[i0],
            "end_date": date_strs[i1],
            "bars": len(idxs),
            "strategy_roi_pct": round(strat_roi, 2),
            "bnh_roi_pct": round(bnh_roi, 2),
            "mdd_pct": round(mdd, 2),
            "in_range": True,
        })
    return out


class VnStockBacktester:
    def __init__(
        self,
        initial_capital: float = 100_000_000.0,
        buy_fee_pct: float = 0.15,
        sell_fee_pct: float = 0.15,
        sell_tax_pct: float = 0.10,
        slippage_pct: float = 0.05,
        exchange: str = "hose",
        sizing_mode: str = "compound_100",
        fixed_order_vnd: float = 100_000_000.0,
        position_pct: float = 50.0,
        max_order_vnd: float = 0.0,
        enforce_t2: bool = True,
        lot_size: int = 100,
        min_avg_val_bn: float = 0.0,
        require_vni_uptrend: bool = False,
    ):
        self.initial_capital = float(initial_capital)
        self.buy_fee_rate = float(buy_fee_pct) / 100.0
        self.sell_cost_rate = (float(sell_fee_pct) + float(sell_tax_pct)) / 100.0
        self.slippage_rate = float(slippage_pct) / 100.0
        self.exchange = (exchange or "hose").lower()
        self.limit_pct = EXCHANGE_FLOOR_LIMIT.get(self.exchange, 7.0)
        self.sizing_mode = sizing_mode or "compound_100"
        self.fixed_order_vnd = float(fixed_order_vnd)
        self.position_pct = float(position_pct)
        self.max_order_vnd = float(max_order_vnd)
        self.enforce_t2 = bool(enforce_t2)
        self.lot_size = max(1, int(lot_size))
        self.min_avg_val_bn = float(min_avg_val_bn or 0.0)
        self.require_vni_uptrend = bool(require_vni_uptrend)

    def prepare_env(
        self,
        df: pd.DataFrame,
        vnindex_df: Optional[pd.DataFrame] = None,
    ) -> Dict[str, Any]:
        times = df["datetime_vn"].astype(str).tolist()
        date_strs = [t[:10] for t in times]
        hours: List[int] = []
        for t in times:
            try:
                hours.append(int(t[11:13]))
            except Exception:
                hours.append(14)

        # Trading day index thực tế (mỗi ngày có giao dịch tăng 1)
        day_idx_arr: List[int] = []
        cur_day = -1
        last_d = ""
        for d in date_strs:
            if d != last_d:
                cur_day += 1
                last_d = d
            day_idx_arr.append(cur_day)

        opens = df["open"].astype(float).tolist()
        highs = df["high"].astype(float).tolist()
        lows = df["low"].astype(float).tolist()
        closes = df["close"].astype(float).tolist()

        # Phát hiện phiên nhốt sàn cứng (open == high == low == close và giảm kịch biên độ)
        floor_locked = [False] * len(df)
        lim_ratio = 1.0 - (self.limit_pct / 100.0) + 0.0025
        for i in range(1, len(df)):
            if closes[i - 1] > 0:
                flat_bar = abs(highs[i] - lows[i]) <= 1e-6 and abs(opens[i] - closes[i]) <= 1e-6
                if flat_bar and closes[i] <= closes[i - 1] * lim_ratio:
                    floor_locked[i] = True

        # Thanh khoản trung bình 20 phiên (tỷ VNĐ)
        avg_val_bn = compute_vnstock_indicator(df, "AVG_VALUE_20D", {}).tolist()

        # Trạng thái VNINDEX > EMA200 theo ngày giao dịch
        vni_uptrend = [True] * len(df)
        if vnindex_df is not None and not vnindex_df.empty:
            vni_ema200 = compute_vnstock_indicator(vnindex_df, "EMA", {"period": 200})
            vni_up_s = (vnindex_df["close"].astype(float) > vni_ema200).astype(bool)
            vni_map = (
                vnindex_df.assign(_d=vnindex_df["datetime_vn"].astype(str).str[:10], _u=vni_up_s)
                .drop_duplicates("_d")
                .set_index("_d")["_u"]
            )
            vni_aligned = pd.Series(date_strs).map(vni_map).ffill().fillna(True).astype(bool)
            vni_uptrend = vni_aligned.tolist()

        return {
            "times": times,
            "date_strs": date_strs,
            "hours": hours,
            "day_idx": day_idx_arr,
            "opens": opens,
            "highs": highs,
            "lows": lows,
            "closes": closes,
            "floor_locked": floor_locked,
            "avg_val_bn": avg_val_bn,
            "vni_uptrend": vni_uptrend,
        }

    def run(
        self,
        df: pd.DataFrame,
        buy_conditions: List[VnRuleCondition],
        sell_conditions: List[VnRuleCondition],
        timeframe: str = "1d",
        stop_loss_pct: Optional[float] = None,
        take_profit_pct: Optional[float] = None,
        trailing_atr_mult: Optional[float] = None,
        trailing_pct: Optional[float] = None,
        tp_tiers: Optional[List[Dict[str, float]]] = None,
        config_name: str = "Cấu hình CKVN",
        vnindex_df: Optional[pd.DataFrame] = None,
        precomputed_cache: Optional[Dict[str, pd.Series]] = None,
        precomputed_env: Optional[Dict[str, Any]] = None,
        cooldown_bars: int = 0,
    ) -> Dict[str, Any]:
        if df.empty or len(df) < 30:
            raise ValueError("Dữ liệu quá ít (cần tối thiểu 30 nến để backtest CKVN).")

        cache = precomputed_cache if precomputed_cache is not None else {}
        env = precomputed_env if precomputed_env is not None else self.prepare_env(df, vnindex_df=vnindex_df)

        buy_sig = pd.Series(True, index=df.index)
        for cond in buy_conditions:
            buy_sig = buy_sig & evaluate_vn_condition_series(df, cond, cache, vnindex_df=vnindex_df)

        if sell_conditions:
            sell_sig = pd.Series(True, index=df.index)
            for cond in sell_conditions:
                sell_sig = sell_sig & evaluate_vn_condition_series(df, cond, cache, vnindex_df=vnindex_df)
        else:
            sell_sig = pd.Series(False, index=df.index)

        atr_series = _resolve_vn_series(df, cache, "ATR", {"period": 14}, vnindex_df=vnindex_df)

        times = env["times"]
        hours = env["hours"]
        day_idx = env["day_idx"]
        opens = env["opens"]
        highs = env["highs"]
        lows = env["lows"]
        closes = env["closes"]
        floor_locked = env["floor_locked"]
        avg_val_bn = env["avg_val_bn"]
        vni_uptrend = env["vni_uptrend"]

        buy_arr = buy_sig.fillna(False).to_numpy(dtype=bool)
        sell_arr = sell_sig.fillna(False).to_numpy(dtype=bool)
        atr_arr = atr_series.to_numpy(dtype=float)

        cash = self.initial_capital
        shares = 0
        entry_price = 0.0
        entry_time = ""
        entry_bar = -1
        entry_day_idx = -1
        entry_cost_total = 0.0
        highest_since_entry = 0.0
        lowest_since_entry = 0.0
        trailing_stop_price = 0.0
        tier_hit = [False, False]
        partial_realized_pnl = 0.0
        initial_shares = 0
        last_exit_bar = -10_000
        tplus_blocked_count = 0
        floor_blocked_count = 0
        skipped_low_cash_lot = 0

        trades: List[Dict[str, Any]] = []
        equity_curve: List[float] = [cash]
        tf_l = timeframe.lower()

        def _can_sell_tplus(i: int) -> bool:
            if not self.enforce_t2:
                return True
            d_diff = day_idx[i] - entry_day_idx
            if tf_l in ("1d", "1w"):
                return d_diff >= 2
            # Khung 1h: từ 13h00 ngày T+2 trở đi (T+2.5)
            return d_diff > 2 or (d_diff == 2 and hours[i] >= 13)

        for i in range(1, len(df)):
            if shares > 0:
                highest_since_entry = max(highest_since_entry, highs[i])
                lowest_since_entry = min(lowest_since_entry, lows[i])

                if trailing_atr_mult and trailing_atr_mult > 0:
                    cand_atr = highest_since_entry - trailing_atr_mult * float(atr_arr[i - 1])
                    trailing_stop_price = max(trailing_stop_price, cand_atr)

                can_sell = _can_sell_tplus(i)
                locked_floor = floor_locked[i]

                exit_reason = None
                exit_price = None

                # Chốt lời từng phần (nếu đã về T+2 và không bị nhốt sàn)
                if tp_tiers and can_sell and not locked_floor:
                    for ti, tier in enumerate(tp_tiers[:2]):
                        if not tier_hit[ti]:
                            tp_target = entry_price * (1.0 + float(tier["target_pct"]) / 100.0)
                            if highs[i] >= tp_target:
                                sell_pct = min(100.0, float(tier["volume_pct"])) / 100.0
                                sell_sh = int((initial_shares * sell_pct) // self.lot_size) * self.lot_size
                                sell_sh = min(shares, max(self.lot_size, sell_sh) if shares >= self.lot_size else shares)
                                if sell_sh > 0:
                                    exec_p = max(opens[i], tp_target) * (1.0 - self.slippage_rate)
                                    proceeds = sell_sh * exec_p * (1.0 - self.sell_cost_rate)
                                    cost_part = entry_cost_total * (sell_sh / max(1, shares))
                                    partial_realized_pnl += proceeds - cost_part
                                    entry_cost_total = max(0.0, entry_cost_total - cost_part)
                                    cash += proceeds
                                    shares -= sell_sh
                                    tier_hit[ti] = True
                                    if shares == 0:
                                        exit_reason = f"Chốt lời 100% ở TP{ti + 1} (+{tier['target_pct']:.0f}%)"
                                        exit_price = exec_p
                                        break

                if shares > 0 and exit_reason is None:
                    # 1. Stop Loss
                    if stop_loss_pct is not None:
                        sl_p = entry_price * (1.0 - abs(float(stop_loss_pct)) / 100.0)
                        if lows[i] <= sl_p:
                            exit_reason = f"Chạm Stop Loss (-{abs(float(stop_loss_pct)):.1f}%)"
                            exit_price = min(opens[i], sl_p)

                    # 2. Trailing Stop %
                    if exit_reason is None and trailing_pct and trailing_pct > 0:
                        t_p = highest_since_entry * (1.0 - abs(float(trailing_pct)) / 100.0)
                        if lows[i] <= t_p:
                            exit_reason = f"Chạm Trailing Stop (-{abs(float(trailing_pct)):.1f}% từ đỉnh)"
                            exit_price = min(opens[i], t_p)

                    # 3. Trailing ATR
                    if exit_reason is None and trailing_atr_mult and trailing_atr_mult > 0 and lows[i] <= trailing_stop_price:
                        exit_reason = f"Chạm Trailing ATR ({trailing_atr_mult}x)"
                        exit_price = min(opens[i], trailing_stop_price)

                    # 4. Take Profit cố định
                    if exit_reason is None and take_profit_pct is not None:
                        tp_p = entry_price * (1.0 + float(take_profit_pct) / 100.0)
                        if highs[i] >= tp_p:
                            exit_reason = f"Chạm Take Profit (+{float(take_profit_pct):.1f}%)"
                            exit_price = max(opens[i], tp_p)

                    # 5. Tín hiệu kỹ thuật đóng lệnh
                    if exit_reason is None and sell_arr[i - 1]:
                        exit_reason = "Đạt tổ hợp chỉ báo Bán"
                        exit_price = opens[i]

                if exit_reason is not None and shares > 0:
                    if not can_sell:
                        tplus_blocked_count += 1
                    elif locked_floor:
                        floor_blocked_count += 1
                    else:
                        exec_exit = float(exit_price) * (1.0 - self.slippage_rate)
                        proceeds = shares * exec_exit * (1.0 - self.sell_cost_rate)
                        cash += proceeds
                        total_pnl_vnd = (proceeds - entry_cost_total) + partial_realized_pnl
                        base_cost = entry_price * initial_shares * (1.0 + self.buy_fee_rate)
                        pnl_pct = (total_pnl_vnd / base_cost) * 100.0 if base_cost > 0 else 0.0
                        mfe_pct = ((highest_since_entry - entry_price) / entry_price) * 100.0 if entry_price > 0 else 0.0
                        mae_pct = ((lowest_since_entry - entry_price) / entry_price) * 100.0 if entry_price > 0 else 0.0

                        trades.append({
                            "entry_time": entry_time,
                            "exit_time": times[i],
                            "entry_price": round(entry_price, 0),
                            "exit_price": round(exec_exit, 0),
                            "shares": initial_shares,
                            "pnl_vnd": round(total_pnl_vnd, 0),
                            "pnl_pct": round(pnl_pct, 2),
                            "mfe_pct": round(mfe_pct, 2),
                            "mae_pct": round(mae_pct, 2),
                            "holding_days": max(0, day_idx[i] - entry_day_idx),
                            "holding_bars": i - entry_bar,
                            "exit_reason": exit_reason,
                        })
                        shares = 0
                        initial_shares = 0
                        entry_cost_total = 0.0
                        partial_realized_pnl = 0.0
                        last_exit_bar = i

            # Kiểm tra điều kiện MUA ở nến đóng i-1 -> khớp mở nến i
            if shares == 0 and buy_arr[i - 1] and (i - last_exit_bar) > cooldown_bars:
                liq_ok = (self.min_avg_val_bn <= 0.0) or (avg_val_bn[i - 1] >= self.min_avg_val_bn)
                vni_ok = (not self.require_vni_uptrend) or bool(vni_uptrend[i - 1])
                if liq_ok and vni_ok:
                    exec_entry = opens[i] * (1.0 + self.slippage_rate)
                    if exec_entry > 0:
                        if self.sizing_mode == "adaptive_vni":
                            mult = 1.0 if vni_uptrend[i - 1] else 0.30
                            alloc_cash = cash * mult
                        elif self.sizing_mode == "fixed_amount":
                            alloc_cash = min(cash, max(0.0, self.fixed_order_vnd))
                        elif self.sizing_mode == "pct_or_cap":
                            pct_amt = cash * (max(1.0, min(100.0, self.position_pct)) / 100.0)
                            if self.max_order_vnd > 0:
                                pct_amt = min(pct_amt, self.max_order_vnd)
                            alloc_cash = min(cash, pct_amt)
                        else:
                            alloc_cash = cash

                        lot_cost = exec_entry * self.lot_size * (1.0 + self.buy_fee_rate)
                        num_lots = int(alloc_cash // lot_cost) if lot_cost > 0 else 0
                        buy_sh = num_lots * self.lot_size
                        if buy_sh >= self.lot_size:
                            total_cost = buy_sh * exec_entry * (1.0 + self.buy_fee_rate)
                            cash -= total_cost
                            shares = buy_sh
                            initial_shares = buy_sh
                            entry_price = exec_entry
                            entry_time = times[i]
                            entry_bar = i
                            entry_day_idx = day_idx[i]
                            entry_cost_total = total_cost
                            highest_since_entry = max(exec_entry, highs[i])
                            lowest_since_entry = min(exec_entry, lows[i])
                            trailing_stop_price = highest_since_entry - (trailing_atr_mult * float(atr_arr[i - 1])) if trailing_atr_mult else 0.0
                            tier_hit = [False, False]
                            partial_realized_pnl = 0.0
                        else:
                            skipped_low_cash_lot += 1

            mark_eq = cash + shares * closes[i]
            equity_curve.append(mark_eq)

        final_equity = cash + shares * closes[-1]
        roi_pct = ((final_equity - self.initial_capital) / self.initial_capital) * 100.0
        bnh_roi_pct = ((closes[-1] - closes[0]) / closes[0]) * 100.0 if closes[0] > 0 else 0.0
        eq_s = pd.Series(equity_curve, dtype=float)
        roll_max = eq_s.cummax()
        mdd_pct = float(((eq_s - roll_max) / roll_max.replace(0.0, np.nan)).min() * 100.0)

        wins = [t for t in trades if t["pnl_pct"] > 0]
        losses = [t for t in trades if t["pnl_pct"] <= 0]
        winrate = (len(wins) / len(trades) * 100.0) if trades else 0.0
        gross_win = sum(t["pnl_vnd"] for t in wins)
        gross_loss = abs(sum(t["pnl_vnd"] for t in losses))
        profit_factor = (gross_win / gross_loss) if gross_loss > 0 else (5.0 if gross_win > 0 else 0.0)

        avg_mfe = float(np.mean([t["mfe_pct"] for t in trades])) if trades else 0.0
        win_max_mae = float(np.min([t["mae_pct"] for t in wins])) if wins else 0.0

        # Downsample biểu đồ vốn tối đa 300 điểm cho nhẹ mobile
        step = max(1, len(equity_curve) // 300)
        eq_pts = []
        base_c0 = closes[0] if closes[0] > 0 else 1.0
        for idx_k in range(0, len(equity_curve), step):
            eq_pts.append({
                "time": times[idx_k],
                "equity": round(float(equity_curve[idx_k]), 0),
                "bnh_equity": round(self.initial_capital * (closes[idx_k] / base_c0), 0),
                "price": round(float(closes[idx_k]), 0),
            })
        if eq_pts and eq_pts[-1]["time"] != times[-1]:
            eq_pts.append({
                "time": times[-1],
                "equity": round(float(equity_curve[-1]), 0),
                "bnh_equity": round(self.initial_capital * (closes[-1] / base_c0), 0),
                "price": round(float(closes[-1]), 0),
            })

        sizing_labels = {
            "compound_100": "100% NAV (Lô 100)",
            "adaptive_vni": "Thích ứng VNINDEX (30% / 100%)",
            "fixed_amount": f"Cố định {self.fixed_order_vnd:,.0f}đ",
            "pct_or_cap": f"{self.position_pct:.0f}% NAV",
        }

        return {
            "config_name": config_name,
            "bars_tested": int(len(df)),
            "bnh_start_price": round(float(df.iloc[0]["close"]), 2) if len(df) else 0.0,
            "bnh_end_price": round(float(df.iloc[-1]["close"]), 2) if len(df) else 0.0,
            "bnh_start_date": str(df.iloc[0]["datetime_vn"])[:10] if len(df) else "",
            "bnh_end_date": str(df.iloc[-1]["datetime_vn"])[:10] if len(df) else "",
            "roi_pct": round(roi_pct, 2),
            "bnh_roi_pct": round(bnh_roi_pct, 2),
            "beat_bnh_pct": round(roi_pct - bnh_roi_pct, 2),
            "final_equity": round(final_equity, 0),
            "initial_capital": round(self.initial_capital, 0),
            "mdd_pct": round(mdd_pct, 2),
            "total_trades": len(trades),
            "win_trades": len(wins),
            "loss_trades": len(losses),
            "winrate": round(winrate, 1),
            "profit_factor": round(profit_factor, 2),
            "avg_mfe_pct": round(avg_mfe, 2),
            "win_max_mae_pct": round(win_max_mae, 2),
            "open_position": shares > 0,
            "open_shares": shares,
            "tplus_blocked_count": tplus_blocked_count,
            "floor_blocked_count": floor_blocked_count,
            "skipped_low_cash_lot": skipped_low_cash_lot,
            "sizing_mode": self.sizing_mode,
            "sizing_label": sizing_labels.get(self.sizing_mode, self.sizing_mode),
            "trades": trades,
            "equity_points": eq_pts,
            "regimes": compute_vnindex_regimes(df, times, equity_curve),
        }
