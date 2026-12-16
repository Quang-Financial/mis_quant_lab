import itertools
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from modules.vnstock.backtester import DEFAULT_VN_MIN_TRADES_BY_TF, VnRuleCondition, VnStockBacktester


def _expand_num(spec: Dict[str, Any]) -> List[float]:
    if not spec or not spec.get("enabled", False):
        return []
    if spec.get("locked", True):
        return [float(spec.get("fixed", 0))]
    mn = float(spec.get("min", 0))
    mx = float(spec.get("max", mn))
    st = max(0.01, float(spec.get("step", 1)))
    vals = []
    cur = mn
    while cur <= mx + 1e-9 and len(vals) < 12:
        vals.append(round(cur, 4))
        cur += st
    return vals or [mn]


def _expand_pair(spec: Dict[str, Any]) -> List[Tuple[int, int]]:
    if not spec or not spec.get("enabled", False):
        return []
    f_vals = [int(x) for x in _expand_num(spec.get("fast", {"enabled": True, "locked": True, "fixed": 20}))]
    s_vals = [int(x) for x in _expand_num(spec.get("slow", {"enabled": True, "locked": True, "fixed": 50}))]
    pairs = []
    for f in f_vals:
        for s in s_vals:
            if f < s:
                pairs.append((f, s))
    return pairs or [(20, 50)]


class VnStockOptimizer:
    def __init__(self, backtester: VnStockBacktester):
        self.backtester = backtester

    def _build_buy_pool(self, buy_specs: Dict[str, Any]) -> Dict[str, List[Any]]:
        pool: Dict[str, List[Any]] = {}
        if buy_specs.get("buy_sepa_stage2", {}).get("enabled"):
            pool["buy_sepa_stage2"] = [True]
        if buy_specs.get("buy_ema_cross", {}).get("enabled"):
            pool["buy_ema_cross"] = _expand_pair(buy_specs["buy_ema_cross"])
        if buy_specs.get("buy_price_vs_ema", {}).get("enabled"):
            pool["buy_price_vs_ema"] = [int(x) for x in _expand_num(buy_specs["buy_price_vs_ema"])]
        if buy_specs.get("buy_rs_vni", {}).get("enabled"):
            pool["buy_rs_vni"] = _expand_num(buy_specs["buy_rs_vni"])
        if buy_specs.get("buy_52w_high", {}).get("enabled"):
            pool["buy_52w_high"] = _expand_num(buy_specs["buy_52w_high"])
        if buy_specs.get("buy_bb_width", {}).get("enabled"):
            pool["buy_bb_width"] = _expand_num(buy_specs["buy_bb_width"])
        if buy_specs.get("buy_cmf", {}).get("enabled"):
            pool["buy_cmf"] = _expand_num(buy_specs["buy_cmf"])
        if buy_specs.get("buy_adx", {}).get("enabled"):
            pool["buy_adx"] = _expand_num(buy_specs["buy_adx"])
        if buy_specs.get("buy_graham_disc", {}).get("enabled"):
            pool["buy_graham_disc"] = _expand_num(buy_specs["buy_graham_disc"])
        if buy_specs.get("buy_vol", {}).get("enabled"):
            pool["buy_vol"] = _expand_num(buy_specs["buy_vol"])
        if buy_specs.get("buy_rsi", {}).get("enabled"):
            pool["buy_rsi"] = _expand_num(buy_specs["buy_rsi"])
        if buy_specs.get("buy_rsi_gt", {}).get("enabled"):
            pool["buy_rsi_gt"] = _expand_num(buy_specs["buy_rsi_gt"])
        if buy_specs.get("buy_mfi", {}).get("enabled"):
            pool["buy_mfi"] = _expand_num(buy_specs["buy_mfi"])
        if buy_specs.get("buy_macd", {}).get("enabled"):
            pool["buy_macd"] = _expand_num(buy_specs["buy_macd"])
        return pool

    def _build_sell_pool(self, sell_specs: Dict[str, Any]) -> Dict[str, List[Any]]:
        pool: Dict[str, List[Any]] = {}
        if sell_specs.get("sell_ema_cross", {}).get("enabled"):
            pool["sell_ema_cross"] = _expand_pair(sell_specs["sell_ema_cross"])
        if sell_specs.get("sell_price_below_ema", {}).get("enabled"):
            pool["sell_price_below_ema"] = [int(x) for x in _expand_num(sell_specs["sell_price_below_ema"])]
        if sell_specs.get("sell_rsi_gt", {}).get("enabled"):
            pool["sell_rsi_gt"] = _expand_num(sell_specs["sell_rsi_gt"])
        if sell_specs.get("sell_macd_lt", {}).get("enabled"):
            pool["sell_macd_lt"] = _expand_num(sell_specs["sell_macd_lt"])
        if sell_specs.get("sell_trailing_pct", {}).get("enabled"):
            pool["sell_trailing_pct"] = _expand_num(sell_specs["sell_trailing_pct"])
        if sell_specs.get("sell_trailing_atr", {}).get("enabled"):
            pool["sell_trailing_atr"] = _expand_num(sell_specs["sell_trailing_atr"])
        if sell_specs.get("sell_stop_loss", {}).get("enabled"):
            pool["sell_stop_loss"] = _expand_num(sell_specs["sell_stop_loss"])
        if sell_specs.get("sell_take_profit", {}).get("enabled"):
            pool["sell_take_profit"] = _expand_num(sell_specs["sell_take_profit"])
        if sell_specs.get("sell_tp_plan", {}).get("enabled"):
            sp = sell_specs["sell_tp_plan"]
            pool["sell_tp_plan"] = [{
                "tp1_pct": float(sp.get("tp1_pct", 12)),
                "tp1_vol": float(sp.get("tp1_vol", 50)),
                "tp2_pct": float(sp.get("tp2_pct", 25)),
                "tp2_vol": float(sp.get("tp2_vol", 30)),
                "tp3_trail_pct": float(sp.get("tp3_trail_pct", 7)),
            }]
        return pool

    def _enumerate_combos(self, pool: Dict[str, List[Any]], mode: str = "all", max_combos: int = 80) -> List[Dict[str, Any]]:
        keys = list(pool.keys())
        if not keys:
            return [{}]
        if mode == "all":
            prod = list(itertools.product(*[pool[k] for k in keys]))
            return [dict(zip(keys, vals)) for vals in prod[:max_combos]]

        # Subset mode (1+2+3)
        sizes = [1, 2, 3] if mode == "subsets" else [1, 2]
        out: List[Dict[str, Any]] = []
        for r in sizes:
            if r > len(keys):
                continue
            for key_sub in itertools.combinations(keys, r):
                for vals in itertools.product(*[pool[k] for k in key_sub]):
                    out.append(dict(zip(key_sub, vals)))
                    if len(out) >= max_combos:
                        return out
        return out or [{}]

    def run(
        self,
        df: pd.DataFrame,
        buy_specs: Dict[str, Any],
        sell_specs: Dict[str, Any],
        timeframe: str = "1d",
        min_trades: Optional[int] = None,
        max_mdd_abs: float = 60.0,
        combo_mode: str = "all",
        sell_combo_mode: str = "all",
        cooldown_bars: int = 0,
        vnindex_df: Optional[pd.DataFrame] = None,
    ) -> Dict[str, Any]:
        req_trades = int(min_trades) if min_trades is not None else DEFAULT_VN_MIN_TRADES_BY_TF.get(timeframe.lower(), 5)
        buy_pool = self._build_buy_pool(buy_specs)
        sell_pool = self._build_sell_pool(sell_specs)

        buy_combos = self._enumerate_combos(buy_pool, mode=combo_mode, max_combos=30)
        sell_combos = self._enumerate_combos(sell_pool, mode=sell_combo_mode, max_combos=12)

        shared_cache: Dict[str, pd.Series] = {}
        main_env = self.backtester.prepare_env(df, vnindex_df=vnindex_df)

        can_wf = len(df) >= 120
        split_idx = int(len(df) * 0.7)
        oos_df = df.iloc[split_idx:].reset_index(drop=True) if can_wf else None
        oos_env = self.backtester.prepare_env(oos_df, vnindex_df=vnindex_df) if oos_df is not None else None
        oos_cache: Dict[str, pd.Series] = {}

        results: List[Dict[str, Any]] = []
        total_tested = 0
        rejected_low = 0
        rejected_mdd = 0

        for b in buy_combos:
            buy_conds: List[VnRuleCondition] = []
            buy_labels: List[str] = []

            if b.get("buy_sepa_stage2"):
                buy_conds.append(VnRuleCondition("BUY", "SEPA_STAGE2", "gt", {"fast": 50, "mid": 150, "slow": 200}, threshold=0.5, label="Minervini SEPA GĐ2"))
                buy_labels.append("SEPA GĐ2")
            if b.get("buy_ema_cross"):
                ef, es = b["buy_ema_cross"]
                buy_conds.append(VnRuleCondition("BUY", "EMA", "ema_gt", {"period": ef}, compare_params={"period": es}, label=f"EMA({ef}) > EMA({es})"))
                buy_labels.append(f"EMA {ef}/{es}")
            if b.get("buy_price_vs_ema") is not None:
                ep = int(b["buy_price_vs_ema"])
                direction = buy_specs.get("buy_price_vs_ema", {}).get("direction", "above")
                b["buy_price_vs_ema_dir"] = direction
                if direction == "above":
                    buy_conds.append(VnRuleCondition("BUY", "EMA", "price_gt_ema", {"period": ep}, label=f"Giá > EMA({ep})"))
                    buy_labels.append(f"Giá>EMA{ep}")
                else:
                    buy_conds.append(VnRuleCondition("BUY", "EMA", "price_lt_ema", {"period": ep}, label=f"Giá < EMA({ep})"))
                    buy_labels.append(f"Giá<EMA{ep}")
            if b.get("buy_rs_vni") is not None:
                rt = float(b["buy_rs_vni"])
                buy_conds.append(VnRuleCondition("BUY", "RS_VNINDEX", "gt", {"period": 20}, threshold=rt, label=f"RS vs VNI(20) > {rt:+.1f}%"))
                buy_labels.append(f"RS>{rt:+.0f}%")
            if b.get("buy_52w_high") is not None:
                hw = float(b["buy_52w_high"])
                buy_conds.append(VnRuleCondition("BUY", "PCT_FROM_52W_HIGH", "gt", {"lookback": 250}, threshold=hw, label=f"Cách đỉnh 52W > {hw:.0f}%"))
                buy_labels.append(f"52W>{hw:.0f}%")
            if b.get("buy_bb_width") is not None:
                bw = float(b["buy_bb_width"])
                buy_conds.append(VnRuleCondition("BUY", "BB_WIDTH", "lt", {"period": 20, "std": 2.0}, threshold=bw, label=f"Nền VCP (BBW < {bw:.0f}%)"))
                buy_labels.append(f"VCP<{bw:.0f}%")
            if b.get("buy_cmf") is not None:
                cm = float(b["buy_cmf"])
                buy_conds.append(VnRuleCondition("BUY", "CMF", "gt", {"period": 20}, threshold=cm, label=f"CMF(20) > {cm:.2f}"))
                buy_labels.append(f"CMF>{cm:.2f}")
            if b.get("buy_adx") is not None:
                ax = float(b["buy_adx"])
                buy_conds.append(VnRuleCondition("BUY", "ADX", "gt", {"period": 14}, threshold=ax, label=f"ADX(14) > {ax:.0f}"))
                buy_labels.append(f"ADX>{ax:.0f}")
            if b.get("buy_graham_disc") is not None:
                gd = float(b["buy_graham_disc"])
                buy_conds.append(VnRuleCondition("BUY", "DISC_EMA200", "lt", {"period": 200}, threshold=gd, label=f"Graham Chiết khấu < {gd:.0f}% EMA200"))
                buy_labels.append(f"Graham<{gd:.0f}%")
            if b.get("buy_vol") is not None:
                vm = float(b["buy_vol"])
                buy_conds.append(VnRuleCondition("BUY", "VOL_RATIO", "gt", {"period": 20}, threshold=vm, label=f"Vol > {vm:.1f}x MA20"))
                buy_labels.append(f"Vol>{vm:.1f}x")
            if b.get("buy_rsi") is not None:
                rl = float(b["buy_rsi"])
                buy_conds.append(VnRuleCondition("BUY", "RSI", "lt", {"period": 14}, threshold=rl, label=f"RSI(14) < {rl:g}"))
                buy_labels.append(f"RSI<{rl:g}")
            if b.get("buy_rsi_gt") is not None:
                rg = float(b["buy_rsi_gt"])
                buy_conds.append(VnRuleCondition("BUY", "RSI", "gt", {"period": 14}, threshold=rg, label=f"RSI(14) > {rg:g}"))
                buy_labels.append(f"RSI>{rg:g}")
            if b.get("buy_mfi") is not None:
                mf = float(b["buy_mfi"])
                buy_conds.append(VnRuleCondition("BUY", "MFI", "lt", {"period": 14}, threshold=mf, label=f"MFI(14) < {mf:g}"))
                buy_labels.append(f"MFI<{mf:g}")
            if b.get("buy_macd") is not None:
                mt = float(b["buy_macd"])
                buy_conds.append(VnRuleCondition("BUY", "MACD_HIST", "gt", {"fast": 12, "slow": 26, "signal": 9}, threshold=mt, label=f"MACD Hist > {mt:g}"))
                buy_labels.append(f"MACD>{mt:g}")

            if not buy_conds:
                continue

            for s in sell_combos:
                total_tested += 1
                sell_conds: List[VnRuleCondition] = []
                sell_labels: List[str] = []

                if s.get("sell_ema_cross"):
                    sef, ses = s["sell_ema_cross"]
                    sell_conds.append(VnRuleCondition("SELL", "EMA", "ema_cross_below", {"period": sef}, compare_params={"period": ses}, label=f"EMA({sef}) cắt xuống EMA({ses})"))
                    sell_labels.append(f"EMA {sef}/{ses}↓")
                if s.get("sell_price_below_ema") is not None:
                    sep = int(s["sell_price_below_ema"])
                    sell_conds.append(VnRuleCondition("SELL", "EMA", "price_lt_ema", {"period": sep}, label=f"Giá < EMA({sep})"))
                    sell_labels.append(f"Giá<EMA{sep}")
                if s.get("sell_rsi_gt") is not None:
                    sr = float(s["sell_rsi_gt"])
                    sell_conds.append(VnRuleCondition("SELL", "RSI", "gt", {"period": 14}, threshold=sr, label=f"RSI(14) > {sr:g}"))
                    sell_labels.append(f"RSI>{sr:g}")
                if s.get("sell_macd_lt") is not None:
                    sm = float(s["sell_macd_lt"])
                    sell_conds.append(VnRuleCondition("SELL", "MACD_HIST", "lt", {"fast": 12, "slow": 26, "signal": 9}, threshold=sm, label=f"MACD < {sm:g}"))
                    sell_labels.append(f"MACD<{sm:g}")

                tp_plan = s.get("sell_tp_plan")
                trailing_pct = s.get("sell_trailing_pct")
                trailing_atr = s.get("sell_trailing_atr")
                stop_loss = s.get("sell_stop_loss")
                take_profit = s.get("sell_take_profit")

                tp_tiers = None
                eff_trail = float(trailing_pct) if trailing_pct else None
                if tp_plan:
                    tp_tiers = [
                        {"target_pct": tp_plan["tp1_pct"], "volume_pct": tp_plan["tp1_vol"]},
                        {"target_pct": tp_plan["tp2_pct"], "volume_pct": tp_plan["tp2_vol"]},
                    ]
                    if tp_plan.get("tp3_trail_pct", 0) > 0:
                        eff_trail = max(eff_trail or 0.0, float(tp_plan["tp3_trail_pct"]))
                    sell_labels.append(f"TP1+{tp_plan['tp1_pct']:g}%/TP2+{tp_plan['tp2_pct']:g}%/Trail-{tp_plan['tp3_trail_pct']:g}%")
                elif eff_trail:
                    sell_labels.append(f"Trail -{eff_trail:g}%")
                if trailing_atr:
                    sell_labels.append(f"ATR {trailing_atr}x")
                if take_profit:
                    sell_labels.append(f"TP +{take_profit:g}%")
                if stop_loss:
                    sell_labels.append(f"SL -{stop_loss:g}%")

                cfg_name = "MUA: " + " + ".join(buy_labels) + (" | BÁN: " + " / ".join(sell_labels) if sell_labels else "")

                res = self.backtester.run(
                    df=df,
                    buy_conditions=buy_conds,
                    sell_conditions=sell_conds,
                    timeframe=timeframe,
                    stop_loss_pct=float(stop_loss) if stop_loss is not None else None,
                    take_profit_pct=float(take_profit) if take_profit is not None else None,
                    trailing_atr_mult=float(trailing_atr) if trailing_atr else None,
                    trailing_pct=eff_trail,
                    tp_tiers=tp_tiers,
                    config_name=cfg_name,
                    vnindex_df=vnindex_df,
                    precomputed_cache=shared_cache,
                    precomputed_env=main_env,
                    cooldown_bars=cooldown_bars,
                )

                total_t = res["total_trades"] + (1 if res["open_position"] else 0)
                if total_t < req_trades:
                    rejected_low += 1
                    continue
                if abs(res["mdd_pct"]) > max_mdd_abs:
                    rejected_mdd += 1
                    continue

                res["params"] = {"buy": dict(b), "sell": dict(s)}
                res["entry_logic"] = " VÀ ".join([c.label for c in buy_conds])
                exit_desc = [c.label for c in sell_conds]
                if tp_plan:
                    exit_desc.insert(0, f"TP1 +{tp_plan['tp1_pct']:g}% / TP2 +{tp_plan['tp2_pct']:g}% / Trail -{tp_plan['tp3_trail_pct']:g}%")
                elif eff_trail:
                    exit_desc.insert(0, f"Trailing -{eff_trail:g}% từ đỉnh")
                if take_profit is not None:
                    exit_desc.append(f"Chốt lời +{take_profit:g}%")
                if stop_loss is not None:
                    exit_desc.append(f"Cắt lỗ -{stop_loss:g}%")
                res["exit_logic"] = " HOẶC ".join(exit_desc) if exit_desc else "Giữ dài hạn"

                # Walk-Forward OOS 30%
                if can_wf and oos_df is not None:
                    try:
                        oos_res = self.backtester.run(
                            df=oos_df,
                            buy_conditions=buy_conds,
                            sell_conditions=sell_conds,
                            timeframe=timeframe,
                            stop_loss_pct=float(stop_loss) if stop_loss is not None else None,
                            take_profit_pct=float(take_profit) if take_profit is not None else None,
                            trailing_atr_mult=float(trailing_atr) if trailing_atr else None,
                            trailing_pct=eff_trail,
                            tp_tiers=tp_tiers,
                            config_name=cfg_name,
                            vnindex_df=vnindex_df,
                            precomputed_cache=oos_cache,
                            precomputed_env=oos_env,
                            cooldown_bars=cooldown_bars,
                        )
                        res["oos_roi_pct"] = oos_res["roi_pct"]
                        res["oos_mdd_pct"] = oos_res["mdd_pct"]
                    except Exception:
                        res["oos_roi_pct"] = None
                        res["oos_mdd_pct"] = None
                else:
                    res["oos_roi_pct"] = None
                    res["oos_mdd_pct"] = None

                # Chấm điểm cân bằng (ROI + PF - MDD penalty)
                pf_score = min(3.5, res["profit_factor"]) * 12.0
                mdd_pen = abs(res["mdd_pct"]) * 0.65
                oos_bonus = 8.0 if (res.get("oos_roi_pct") is not None and res["oos_roi_pct"] > 0) else 0.0
                res["score"] = round(res["roi_pct"] * 0.45 + pf_score - mdd_pen + oos_bonus, 1)
                results.append(res)

        results.sort(key=lambda x: (x["roi_pct"], x["score"]), reverse=True)
        return {
            "total_tested": total_tested,
            "passed_count": len(results),
            "rejected_low_trades": rejected_low,
            "rejected_high_mdd": rejected_mdd,
            "candles_count": len(df),
            "results": results[:50],
        }
