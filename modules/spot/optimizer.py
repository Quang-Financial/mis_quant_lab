import itertools
from typing import Any, Dict, List, Optional

import pandas as pd

from modules.spot.backtester import DEFAULT_MIN_TRADES_BY_TF, RuleCondition, SpotBacktester

ENTRY_INDICATOR_KEYS = ("ema_cross", "rsi_buy", "vol_mult", "macd_hist", "mfi_buy", "bb_buy")


class SpotOptimizer:
    """
    Bộ tạo tổ hợp & tối ưu hóa tham số (Phễu 3 tầng):
    - Hỗ trợ 2 chế độ:
      1) Tách riêng Ô MUA (buy_specs) & Ô BÁN (sell_specs) độc lập.
      2) Tương thích ngược param_grid phẳng cũ.
    - Hỗ trợ combo_mode: 'all', 'solo' (1 chỉ báo), 'pairs' (2 chỉ báo), 'triples' (3 chỉ báo), 'auto_123' (1+2+3).
    """

    def __init__(self, backtester: Optional[SpotBacktester] = None):
        self.backtester = backtester or SpotBacktester()

    @staticmethod
    def expand_param_spec(spec: Dict[str, Any]) -> List[Any]:
        if not spec.get("enabled", True):
            return [None]
        if spec.get("locked", True):
            return [spec.get("fixed")]
        p_min = float(spec["min"])
        p_max = float(spec["max"])
        step = max(1e-6, float(spec.get("step", 1)))
        vals = []
        cur = p_min
        while cur <= p_max + 1e-6:
            vals.append(int(round(cur)) if float(cur).is_integer() and float(step).is_integer() else round(cur, 3))
            cur += step
        return vals or [spec.get("fixed")]

    def _expand_pair(self, spec: Dict[str, Any]) -> List[Optional[tuple]]:
        if not spec.get("enabled", True):
            return [None]
        fasts = self.expand_param_spec(spec.get("fast", {"locked": True, "fixed": 20}))
        slows = self.expand_param_spec(spec.get("slow", {"locked": True, "fixed": 50}))
        pairs = [(int(f), int(s)) for f in fasts for s in slows if f is not None and s is not None and int(f) < int(s)]
        return pairs or [None]

    @staticmethod
    def _build_subsets(keys: List[str], mode: str) -> List[tuple]:
        n = len(keys)
        if n == 0:
            return []
        if mode == "solo":
            return list(itertools.combinations(keys, 1))
        if mode == "pairs":
            return list(itertools.combinations(keys, min(2, n)))
        if mode == "triples":
            return list(itertools.combinations(keys, min(3, n)))
        if mode == "auto_123":
            subs = []
            for r in (1, 2, 3):
                if r <= n:
                    subs.extend(itertools.combinations(keys, r))
            return subs
        return [tuple(keys)]

    def _expand_buy_sell_combos(
        self,
        buy_specs: Dict[str, Dict[str, Any]],
        sell_specs: Dict[str, Dict[str, Any]],
        combo_mode: str = "all",
        sell_combo_mode: str = "all",
    ) -> List[Dict[str, Any]]:
        enabled_buy_keys = [k for k, sp in buy_specs.items() if sp.get("enabled", True)]
        if not enabled_buy_keys:
            return []

        n = len(enabled_buy_keys)
        if combo_mode == "all":
            subsets = [tuple(enabled_buy_keys)]
        elif combo_mode == "solo":
            subsets = list(itertools.combinations(enabled_buy_keys, 1))
        elif combo_mode == "pairs":
            subsets = list(itertools.combinations(enabled_buy_keys, min(2, n)))
        elif combo_mode == "triples":
            subsets = list(itertools.combinations(enabled_buy_keys, min(3, n)))
        elif combo_mode == "auto_123":
            subsets = []
            for r in (1, 2, 3):
                if r <= n:
                    subsets.extend(itertools.combinations(enabled_buy_keys, r))
        else:
            subsets = [tuple(enabled_buy_keys)]

        # Expand SELL side theo sell_combo_mode (all, solo, pairs, triples, auto_123)
        sell_keys = [k for k, sp in sell_specs.items() if sp.get("enabled", True)]
        if not sell_keys:
            sell_combos = [{}]
        else:
            sell_subsets = self._build_subsets(sell_keys, sell_combo_mode)
            sell_combos = []
            for s_sub in sell_subsets:
                s_lists = []
                for sk in s_sub:
                    sp = sell_specs[sk]
                    if sp.get("isPair"):
                        s_lists.append(self._expand_pair(sp))
                    elif sp.get("isTpPlan"):
                        s_lists.append([{
                            "tp1_pct": float(sp.get("tp1_pct", 150)),
                            "tp1_vol": float(sp.get("tp1_vol", 40)),
                            "tp2_pct": float(sp.get("tp2_pct", 250)),
                            "tp2_vol": float(sp.get("tp2_vol", 30)),
                            "tp3_trail_pct": float(sp.get("tp3_trail_pct", 15)),
                        }])
                    else:
                        s_lists.append(self.expand_param_spec(sp))
                for sc in itertools.product(*s_lists):
                    sell_combos.append(dict(zip(s_sub, sc)))

        all_combos: List[Dict[str, Any]] = []
        seen = set()
        for sub in subsets:
            buy_lists = []
            for bk in sub:
                sp = buy_specs[bk]
                if sp.get("isPair"):
                    buy_lists.append(self._expand_pair(sp))
                else:
                    vals = self.expand_param_spec(sp)
                    if sp.get("optional") and combo_mode == "all":
                        vals = [None] + vals
                    buy_lists.append(vals)

            for bc in itertools.product(*buy_lists):
                b_dict = dict(zip(sub, bc))
                # Bỏ qua nếu tất cả đều None
                if all(v is None for v in b_dict.values()):
                    continue
                for s_dict in sell_combos:
                    sig = (
                        tuple(sorted((k, str(v)) for k, v in b_dict.items() if v is not None)),
                        tuple(sorted((k, str(v)) for k, v in s_dict.items() if v is not None)),
                    )
                    if sig not in seen:
                        seen.add(sig)
                        all_combos.append({"buy": b_dict, "sell": s_dict})
        return all_combos

    def _convert_legacy_param_grid(self, param_grid: Dict[str, Dict[str, Any]]) -> tuple:
        buy_specs: Dict[str, Dict[str, Any]] = {}
        sell_specs: Dict[str, Dict[str, Any]] = {}
        if "ema_cross" in param_grid:
            sp = param_grid["ema_cross"]
            buy_specs["buy_ema_cross"] = sp
            if sp.get("enabled", True):
                sell_specs["sell_ema_cross"] = sp
        elif "ema_fast" in param_grid or "ema_slow" in param_grid:
            f_sp = param_grid.get("ema_fast", {"locked": True, "fixed": 20})
            s_sp = param_grid.get("ema_slow", {"locked": True, "fixed": 50})
            en = f_sp.get("enabled", True) and s_sp.get("enabled", True)
            pair_sp = {"isPair": True, "enabled": en, "fast": f_sp, "slow": s_sp}
            buy_specs["buy_ema_cross"] = pair_sp
            if en:
                sell_specs["sell_ema_cross"] = pair_sp

        mapping_buy = {
            "rsi_buy": "buy_rsi",
            "vol_mult": "buy_vol",
            "macd_hist": "buy_macd",
            "mfi_buy": "buy_mfi",
            "bb_buy": "buy_bb",
        }
        for old_k, new_k in mapping_buy.items():
            if old_k in param_grid:
                buy_specs[new_k] = param_grid[old_k]

        if "trailing_atr" in param_grid:
            sell_specs["sell_trailing_atr"] = param_grid["trailing_atr"]
        if "stop_loss" in param_grid:
            sell_specs["sell_stop_loss"] = param_grid["stop_loss"]
        # Nếu không có EMA nhưng có RSI ở legacy, giữ hành vi thoát RSI > 70
        if not buy_specs.get("buy_ema_cross", {}).get("enabled", False) and buy_specs.get("buy_rsi", {}).get("enabled", False):
            sell_specs.setdefault("sell_rsi_gt", {"enabled": True, "locked": True, "fixed": 70})
        return buy_specs, sell_specs

    def run_grid_or_manual(
        self,
        df: pd.DataFrame,
        timeframe: str,
        param_grid: Optional[Dict[str, Dict[str, Any]]] = None,
        min_trades: Optional[int] = None,
        max_mdd_abs: float = 35.0,
        use_walk_forward: bool = True,
        combo_mode: str = "all",
        sell_combo_mode: str = "all",
        buy_specs: Optional[Dict[str, Dict[str, Any]]] = None,
        sell_specs: Optional[Dict[str, Dict[str, Any]]] = None,
        cooldown_bars: int = 0,
    ) -> Dict[str, Any]:
        if buy_specs is None or sell_specs is None:
            buy_specs, sell_specs = self._convert_legacy_param_grid(param_grid or {})

        combos = self._expand_buy_sell_combos(buy_specs, sell_specs, combo_mode=combo_mode, sell_combo_mode=sell_combo_mode)
        req_trades = min_trades if min_trades is not None else DEFAULT_MIN_TRADES_BY_TF.get(timeframe, 10)
        if len(df) < 120 and timeframe in ("1h", "4h"):
            req_trades = max(2, req_trades // 3)

        shared_cache: Dict[str, pd.Series] = {}
        passed_results: List[Dict[str, Any]] = []
        rejected_zero_or_low = 0
        rejected_mdd = 0
        max_trades_seen = 0
        max_mdd_seen = 0.0

        can_wf = use_walk_forward and len(df) >= 150 and timeframe not in ("1w", "1M")
        split_idx = int(len(df) * 0.7)
        main_env = self.backtester.prepare_env(df)
        oos_df = df.iloc[split_idx:].reset_index(drop=True) if can_wf else None
        oos_env = self.backtester.prepare_env(oos_df) if can_wf and oos_df is not None else None
        oos_shared_cache: Dict[str, pd.Series] = {}

        for combo in combos:
            b = combo["buy"]
            s = combo["sell"]

            buy_conds: List[RuleCondition] = []
            buy_labels: List[str] = []

            if b.get("buy_ema_cross"):
                ef, es = b["buy_ema_cross"]
                buy_conds.append(RuleCondition("BUY", "EMA", "ema_gt", {"period": ef}, compare_params={"period": es}, label=f"EMA({ef}) > EMA({es})"))
                buy_labels.append(f"EMA {ef}/{es}")
            if b.get("buy_price_vs_ema") is not None:
                ema_p = int(b["buy_price_vs_ema"])
                direction = buy_specs["buy_price_vs_ema"].get("direction", "below")
                b["buy_price_vs_ema_dir"] = direction
                if direction == "above":
                    buy_conds.append(RuleCondition("BUY", "EMA", "price_gt_ema", {"period": ema_p}, label=f"Giá > EMA({ema_p})"))
                    buy_labels.append(f"Giá>EMA{ema_p}")
                else:
                    buy_conds.append(RuleCondition("BUY", "EMA", "price_lt_ema", {"period": ema_p}, label=f"Giá < EMA({ema_p})"))
                    buy_labels.append(f"Giá<EMA{ema_p}")
            if b.get("buy_rsi") is not None:
                thr = float(b["buy_rsi"])
                buy_conds.append(RuleCondition("BUY", "RSI", "lt", {"period": 14}, threshold=thr, label=f"RSI(14) < {thr}"))
                buy_labels.append(f"RSI<{thr}")
            if b.get("buy_rsi_div") is not None:
                lb = int(b["buy_rsi_div"])
                buy_conds.append(RuleCondition("BUY", "RSI_BULL_DIV", "gt", {"period": 14, "lookback": lb}, threshold=0.5, label=f"RSI(14) Phân kỳ Dương ({lb} nến)"))
                buy_labels.append(f"RSI PK Dương({lb})")
            if b.get("buy_vol") is not None:
                vm = float(b["buy_vol"])
                buy_conds.append(RuleCondition("BUY", "VOL_RATIO", "gt", {"period": 20}, threshold=vm, label=f"Vol > {vm}x MA20"))
                buy_labels.append(f"Vol>{vm}x")
            if b.get("buy_macd") is not None:
                mt = float(b["buy_macd"])
                buy_conds.append(RuleCondition("BUY", "MACD_HIST", "gt", {"fast": 12, "slow": 26, "signal": 9}, threshold=mt, label=f"MACD Hist > {mt}"))
                buy_labels.append(f"MACD>{mt}")
            if b.get("buy_mfi") is not None:
                mf = float(b["buy_mfi"])
                buy_conds.append(RuleCondition("BUY", "MFI", "lt", {"period": 14}, threshold=mf, label=f"MFI(14) < {mf}"))
                buy_labels.append(f"MFI<{mf}")
            if b.get("buy_bb") is not None:
                bb = float(b["buy_bb"])
                buy_conds.append(RuleCondition("BUY", "BB_PCT", "lt", {"period": 20, "std": 2.0}, threshold=bb, label=f"BB %B < {bb}"))
                buy_labels.append(f"BB<{bb}")

            if not buy_conds:
                continue

            sell_conds: List[RuleCondition] = []
            sell_labels: List[str] = []

            if s.get("sell_ema_cross"):
                sef, ses = s["sell_ema_cross"]
                sell_conds.append(RuleCondition("SELL", "EMA", "ema_cross_below", {"period": sef}, compare_params={"period": ses}, label=f"EMA({sef}) cắt xuống EMA({ses})"))
                sell_labels.append(f"EMA {sef}/{ses}↓")
            if s.get("sell_rsi_gt") is not None:
                sr = float(s["sell_rsi_gt"])
                sell_conds.append(RuleCondition("SELL", "RSI", "gt", {"period": 14}, threshold=sr, label=f"RSI(14) > {sr}"))
                sell_labels.append(f"RSI>{sr}")
            if s.get("sell_rsi_div") is not None:
                slb = int(s["sell_rsi_div"])
                sell_conds.append(RuleCondition("SELL", "RSI_BEAR_DIV", "gt", {"period": 14, "lookback": slb}, threshold=0.5, label=f"RSI(14) Phân kỳ Âm ({slb} nến)"))
                sell_labels.append(f"RSI PK Âm({slb})")
            if s.get("sell_macd_lt") is not None:
                sm = float(s["sell_macd_lt"])
                sell_conds.append(RuleCondition("SELL", "MACD_HIST", "lt", {"fast": 12, "slow": 26, "signal": 9}, threshold=sm, label=f"MACD Hist < {sm}"))
                sell_labels.append(f"MACD<{sm}")
            if s.get("sell_bb_gt") is not None:
                sbb = float(s["sell_bb_gt"])
                sell_conds.append(RuleCondition("SELL", "BB_PCT", "gt", {"period": 20, "std": 2.0}, threshold=sbb, label=f"BB %B > {sbb}"))
                sell_labels.append(f"BB>{sbb}")

            trailing_atr = s.get("sell_trailing_atr")
            trailing_pct = s.get("sell_trailing_pct")
            tp_plan = s.get("sell_tp_plan")
            stop_loss = s.get("sell_stop_loss")
            take_profit = s.get("sell_take_profit")

            tp_tiers = None
            eff_trail_pct = float(trailing_pct) if trailing_pct else None
            if tp_plan:
                tp_tiers = [
                    {"target_pct": tp_plan["tp1_pct"], "volume_pct": tp_plan["tp1_vol"]},
                    {"target_pct": tp_plan["tp2_pct"], "volume_pct": tp_plan["tp2_vol"]},
                ]
                if tp_plan.get("tp3_trail_pct", 0) > 0:
                    eff_trail_pct = max(eff_trail_pct or 0.0, float(tp_plan["tp3_trail_pct"]))
                sell_labels.append(f"TP1 +{tp_plan['tp1_pct']}%({tp_plan['tp1_vol']}%) / TP2 +{tp_plan['tp2_pct']}%({tp_plan['tp2_vol']}%) / Trail -{tp_plan['tp3_trail_pct']}%")
            elif trailing_pct:
                sell_labels.append(f"Trail -{trailing_pct}%")

            if trailing_atr:
                sell_labels.append(f"ATR {trailing_atr}x")
            if take_profit:
                sell_labels.append(f"TP +{take_profit}%")
            if stop_loss:
                sell_labels.append(f"SL -{stop_loss}%")

            cfg_name = "MUA: " + " + ".join(buy_labels) + (" | BÁN: " + " / ".join(sell_labels) if sell_labels else "")

            sl_val = float(stop_loss) if stop_loss is not None else None
            tp_val = float(take_profit) if take_profit is not None else None
            atr_val = float(trailing_atr) if trailing_atr else None

            res = self.backtester.run(
                df=df,
                buy_conditions=buy_conds,
                sell_conditions=sell_conds,
                timeframe=timeframe,
                stop_loss_pct=sl_val,
                take_profit_pct=tp_val,
                trailing_atr_mult=atr_val,
                trailing_pct=eff_trail_pct,
                tp_tiers=tp_tiers,
                config_name=cfg_name,
                precomputed_cache=shared_cache,
                precomputed_env=main_env,
                cooldown_bars=cooldown_bars,
            )

            total_t = res["total_trades"] + (1 if res["open_position"] else 0)
            max_trades_seen = max(max_trades_seen, total_t)
            max_mdd_seen = max(max_mdd_seen, abs(res["mdd_pct"]))

            if total_t < req_trades:
                rejected_zero_or_low += 1
                continue
            if abs(res["mdd_pct"]) > max_mdd_abs:
                rejected_mdd += 1
                continue

            res["params"] = {"buy": b, "sell": s}
            res["entry_logic"] = " VÀ ".join([c.label for c in buy_conds])
            exit_desc = [c.label for c in sell_conds]
            if tp_plan:
                exit_desc.insert(0, f"TP1 +{tp_plan['tp1_pct']}%({tp_plan['tp1_vol']}%) / TP2 +{tp_plan['tp2_pct']}%({tp_plan['tp2_vol']}%) / Trail -{tp_plan['tp3_trail_pct']}%")
            elif eff_trail_pct:
                exit_desc.insert(0, f"Trailing -{eff_trail_pct}% từ đỉnh")
            if take_profit is not None:
                exit_desc.insert(0, f"Take Profit +{take_profit}%")
            if stop_loss is not None:
                exit_desc.insert(0, f"Stop Loss -{stop_loss}%")
            if trailing_atr:
                exit_desc.insert(0, f"Trailing {trailing_atr}xATR")
            res["exit_logic"] = " | ".join(exit_desc) if exit_desc else "Không có điều kiện bán"

            if can_wf and oos_df is not None:
                oos_res = self.backtester.run(
                    df=oos_df,
                    buy_conditions=buy_conds,
                    sell_conditions=sell_conds,
                    timeframe=timeframe,
                    stop_loss_pct=sl_val,
                    take_profit_pct=tp_val,
                    trailing_atr_mult=atr_val,
                    trailing_pct=eff_trail_pct,
                    tp_tiers=tp_tiers,
                    config_name=cfg_name,
                    precomputed_cache=oos_shared_cache,
                    precomputed_env=oos_env,
                    include_extras=False,
                    cooldown_bars=cooldown_bars,
                )
                res["oos_roi_pct"] = oos_res["roi_pct"]
                res["oos_mdd_pct"] = oos_res["mdd_pct"]
                if oos_res["roi_pct"] > 0:
                    res["eval_notes"].append(f"Vượt kiểm chứng Out-of-Sample 30% gần nhất (ROI +{oos_res['roi_pct']}%).")

            passed_results.append(res)

        passed_results.sort(key=lambda x: x["score"], reverse=True)

        diagnostic_hint = ""
        if not passed_results:
            if not combos:
                diagnostic_hint = "Chưa có tổ hợp nào hợp lệ (hãy bật ít nhất 1 chỉ báo trong Ô MUA và kiểm tra EMA Nhanh < EMA Chậm)."
            elif rejected_zero_or_low > 0 and max_trades_seen < req_trades:
                diagnostic_hint = (
                    f"Trên {len(df)} nến {timeframe.upper()}, cấu hình phát sinh tối đa {max_trades_seen} lệnh "
                    f"(chưa đạt ngưỡng Số lệnh tối thiểu = {req_trades}). Hãy bấm 'Tải / Cập nhật Nến' để lấy thêm dữ liệu dài hơn "
                    f"hoặc giảm Số lệnh tối thiểu xuống {max(1, max_trades_seen)}."
                )
            elif rejected_mdd > 0:
                diagnostic_hint = (
                    f"Có cấu hình đủ số lệnh nhưng MDD lên tới -{round(max_mdd_seen, 1)}% "
                    f"(vượt ngưỡng MDD tối đa {max_mdd_abs}%). Hãy nới MDD tối đa hoặc bật Stop Loss / Trailing ATR ở Ô BÁN."
                )

        return {
            "candles_count": len(df),
            "combo_mode": combo_mode,
            "total_tested": len(combos),
            "passed_count": len(passed_results),
            "rejected_low_trades": rejected_zero_or_low,
            "rejected_high_mdd": rejected_mdd,
            "min_trades_threshold": req_trades,
            "max_trades_seen": max_trades_seen,
            "walk_forward_applied": can_wf,
            "diagnostic_hint": diagnostic_hint,
            "results": passed_results,
        }
