"""3-Stage Sequential Quant Backtest & Walk-Forward Engine (V2 - Orthogonal Pools).

Improvements over V1:
1. Splits Buy Space into 2 non-conflicting regimes:
   - VALUE_DIP (Mean Reversion / Tích sản chiết khấu)
   - TREND_MOMENTUM (Trend Following / Đánh sóng dẫn dắt)
2. Removes biased max_buy_per_k truncation (tests 100% of surviving combos >= min_trades).
3. Sequential k = 1 -> 2 -> 3 -> 4 inside each pool to measure incremental edge.
4. Full Parameter Plateau check on BOTH Buy thresholds (+/- 1 step) and Sell stops.
"""

import argparse
import csv
import itertools
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from core.database import DatabaseManager
from core.parquet_store import ParquetCandleStore
from modules.vnstock.backtester import (
    VnRuleCondition,
    VnStockBacktester,
    evaluate_vn_condition_series,
)
from modules.vnstock.data_fetcher import VnStockDataFetcher

VN_TZ = timezone(timedelta(hours=7))

# 2 rổ chỉ báo tách biệt triết lý (không ghép xung đột, mỗi nhóm đại diện 1 góc nhìn độc lập)
BUY_POOLS: Dict[str, Dict[str, List[Tuple[str, VnRuleCondition]]]] = {
    "VALUE_DIP": {
        "LOCATION": [
            ("Giá<EMA200", VnRuleCondition("BUY", "EMA", "price_lt_ema", {"period": 200}, label="Giá<EMA(200)")),
            ("Giá<EMA100", VnRuleCondition("BUY", "EMA", "price_lt_ema", {"period": 100}, label="Giá<EMA(100)")),
        ],
        "OVERSOLD": [
            ("RSI<30", VnRuleCondition("BUY", "RSI", "lt", {"period": 14}, threshold=30.0, label="RSI<30")),
            ("RSI<35", VnRuleCondition("BUY", "RSI", "lt", {"period": 14}, threshold=35.0, label="RSI<35")),
            ("RSI<40", VnRuleCondition("BUY", "RSI", "lt", {"period": 14}, threshold=40.0, label="RSI<40")),
        ],
        "FLOW": [
            ("CMF>0.00", VnRuleCondition("BUY", "CMF", "gt", {"period": 20}, threshold=0.00, label="CMF>0.00")),
            ("CMF>0.02", VnRuleCondition("BUY", "CMF", "gt", {"period": 20}, threshold=0.02, label="CMF>0.02")),
            ("CMF>0.04", VnRuleCondition("BUY", "CMF", "gt", {"period": 20}, threshold=0.04, label="CMF>0.04")),
        ],
        "VOL": [
            ("Vol>1.2x", VnRuleCondition("BUY", "VOL_RATIO", "gt", {"period": 20}, threshold=1.2, label="Vol>1.2x")),
            ("Vol>1.5x", VnRuleCondition("BUY", "VOL_RATIO", "gt", {"period": 20}, threshold=1.5, label="Vol>1.5x")),
        ],
    },
    "TREND_MOMENTUM": {
        "TREND": [
            ("EMA20>EMA50", VnRuleCondition("BUY", "EMA", "ema_gt", {"period": 20}, compare_params={"period": 50}, label="EMA(20)>EMA(50)")),
            ("Giá>EMA50", VnRuleCondition("BUY", "EMA", "price_gt_ema", {"period": 50}, label="Giá>EMA(50)")),
            ("SEPA_GĐ2", VnRuleCondition("BUY", "SEPA_STAGE2", "gt", {"fast": 50, "mid": 150, "slow": 200}, threshold=0.5, label="SEPA GĐ2")),
        ],
        "MOMENTUM": [
            ("RSI>50", VnRuleCondition("BUY", "RSI", "gt", {"period": 14}, threshold=50.0, label="RSI>50")),
            ("RSI>55", VnRuleCondition("BUY", "RSI", "gt", {"period": 14}, threshold=55.0, label="RSI>55")),
            ("RSI>60", VnRuleCondition("BUY", "RSI", "gt", {"period": 14}, threshold=60.0, label="RSI>60")),
        ],
        "FLOW": [
            ("CMF>0.00", VnRuleCondition("BUY", "CMF", "gt", {"period": 20}, threshold=0.00, label="CMF>0.00")),
            ("CMF>0.02", VnRuleCondition("BUY", "CMF", "gt", {"period": 20}, threshold=0.02, label="CMF>0.02")),
            ("CMF>0.05", VnRuleCondition("BUY", "CMF", "gt", {"period": 20}, threshold=0.05, label="CMF>0.05")),
        ],
        "VOL": [
            ("Vol>1.2x", VnRuleCondition("BUY", "VOL_RATIO", "gt", {"period": 20}, threshold=1.2, label="Vol>1.2x")),
            ("Vol>1.5x", VnRuleCondition("BUY", "VOL_RATIO", "gt", {"period": 20}, threshold=1.5, label="Vol>1.5x")),
        ],
    },
}

SELL_COMBOS_BY_POOL: Dict[str, List[Dict[str, Any]]] = {
    "VALUE_DIP": [
        {"label": "Trail-10%", "trailing_pct": 10.0, "stop_loss_pct": None, "sell_conds": []},
        {"label": "Trail-12%", "trailing_pct": 12.0, "stop_loss_pct": None, "sell_conds": []},
        {"label": "Trail-14%", "trailing_pct": 14.0, "stop_loss_pct": None, "sell_conds": []},
        {"label": "Trail-12%/SL-12%", "trailing_pct": 12.0, "stop_loss_pct": 12.0, "sell_conds": []},
        {"label": "Trail-12%/RSI>75", "trailing_pct": 12.0, "stop_loss_pct": None, "sell_conds": [VnRuleCondition("SELL", "RSI", "gt", {"period": 14}, threshold=75.0, label="RSI>75")]},
    ],
    "TREND_MOMENTUM": [
        {"label": "Trail-7%/SL-7%", "trailing_pct": 7.0, "stop_loss_pct": 7.0, "sell_conds": []},
        {"label": "Trail-9%/SL-7%", "trailing_pct": 9.0, "stop_loss_pct": 7.0, "sell_conds": []},
        {"label": "Trail-10%/SL-8%", "trailing_pct": 10.0, "stop_loss_pct": 8.0, "sell_conds": []},
        {"label": "Trail-8%/RSI>80", "trailing_pct": 8.0, "stop_loss_pct": 7.0, "sell_conds": [VnRuleCondition("SELL", "RSI", "gt", {"period": 14}, threshold=80.0, label="RSI>80")]},
    ],
}


def _build_buy_combos_for_k(pool: Dict[str, List[Tuple[str, VnRuleCondition]]], k: int) -> List[Dict[str, Any]]:
    groups = list(pool.keys())
    if k > len(groups) or k < 1:
        return []
    combos: List[Dict[str, Any]] = []
    for grp_sub in itertools.combinations(groups, k):
        opts = [[(g, lbl, cond, idx) for idx, (lbl, cond) in enumerate(pool[g])] for g in grp_sub]
        for choice in itertools.product(*opts):
            combos.append({
                "k": k,
                "items": choice,  # tuple of (group, label, VnRuleCondition, idx_in_group)
                "label": " + ".join(x[1] for x in choice),
            })
    return combos


def _run_full_plateau_check(
    bt: VnStockBacktester,
    pool: Dict[str, List[Tuple[str, VnRuleCondition]]],
    is_df: pd.DataFrame,
    vni_df: Optional[pd.DataFrame],
    is_cache: Dict[str, pd.Series],
    is_env: Dict[str, Any],
    buy_items: Tuple[Tuple[str, str, VnRuleCondition, int], ...],
    sell_cfg: Dict[str, Any],
    timeframe: str,
) -> float:
    """Test +/- 1 step neighbors on BOTH Buy conditions and Sell stops."""
    base_conds = [x[2] for x in buy_items]
    base_trail = sell_cfg.get("trailing_pct") or 10.0
    base_sl = sell_cfg.get("stop_loss_pct")

    test_variants: List[Tuple[List[VnRuleCondition], float, Optional[float]]] = [
        (base_conds, max(4.0, base_trail - 2.0), base_sl),
        (base_conds, base_trail + 2.0, base_sl),
    ]
    if base_sl is not None:
        test_variants.append((base_conds, base_trail, max(4.0, base_sl - 1.5)))
        test_variants.append((base_conds, base_trail, base_sl + 1.5))

    # Neighbor variants on Buy thresholds (+/- 1 index in same group)
    for pos, (grp, _lbl, _cond, idx) in enumerate(buy_items):
        grp_list = pool[grp]
        for delta in (-1, 1):
            n_idx = idx + delta
            if 0 <= n_idx < len(grp_list):
                mod_conds = list(base_conds)
                mod_conds[pos] = grp_list[n_idx][1]
                test_variants.append((mod_conds, base_trail, base_sl))

    if not test_variants:
        return 0.0

    passed = 0
    for conds, tr, sl in test_variants:
        res = bt.run(
            df=is_df,
            buy_conditions=conds,
            sell_conditions=sell_cfg["sell_conds"],
            timeframe=timeframe,
            stop_loss_pct=sl,
            trailing_pct=tr,
            config_name="PlateauCheck",
            vnindex_df=vni_df,
            precomputed_cache=is_cache,
            precomputed_env=is_env,
        )
        if res["roi_pct"] > 0 and res["profit_factor"] >= 1.3:
            passed += 1
    return round((passed / len(test_variants)) * 100.0, 1)


def run_symbol_pool_sequential(
    sym: str,
    ex: str,
    pool_name: str,
    df: pd.DataFrame,
    vni_df: Optional[pd.DataFrame],
    timeframe: str,
    sizes: Tuple[int, ...] = (1, 2, 3, 4),
) -> Dict[str, Any]:
    min_trades = 6 if timeframe == "1d" else 3
    if df.empty or len(df) < 120:
        return {
            "symbol": sym,
            "exchange": ex.upper(),
            "pool": pool_name,
            "timeframe": timeframe,
            "candles": len(df),
            "tier_results": [],
            "best_overall": None,
        }

    pool = BUY_POOLS[pool_name]
    sell_list = SELL_COMBOS_BY_POOL[pool_name]

    split_idx = int(len(df) * 0.7)
    is_df = df.iloc[:split_idx].reset_index(drop=True)
    oos_df = df.iloc[split_idx:].reset_index(drop=True)

    bt = VnStockBacktester(
        initial_capital=100_000_000.0,
        exchange=ex,
        enforce_t2=True,
        lot_size=100,
        min_avg_val_bn=5.0,
        require_vni_uptrend=False,
    )
    is_cache: Dict[str, pd.Series] = {}
    is_env = bt.prepare_env(is_df, vnindex_df=vni_df)
    oos_cache: Dict[str, pd.Series] = {}
    oos_env = bt.prepare_env(oos_df, vnindex_df=vni_df)

    atom_masks: Dict[str, pd.Series] = {}
    for _, items in pool.items():
        for lbl, cond in items:
            atom_masks[lbl] = evaluate_vn_condition_series(is_df, cond, is_cache, vnindex_df=vni_df).fillna(False)

    tier_results: List[Dict[str, Any]] = []
    all_validated: List[Dict[str, Any]] = []

    for k in sorted(sizes):
        k_combos = _build_buy_combos_for_k(pool, k)
        survived_k: List[Dict[str, Any]] = []
        for bc in k_combos:
            mask = pd.Series(True, index=is_df.index)
            for _grp, lbl, _cond, _idx in bc["items"]:
                mask = mask & atom_masks[lbl]
            sig_n = int(mask.sum())
            if sig_n >= min_trades:
                bc["signal_bars"] = sig_n
                survived_k.append(bc)

        # No biased truncation: evaluate 100% of surviving combinations
        is_cands: List[Dict[str, Any]] = []
        stage2_runs = 0
        for bc in survived_k:
            buy_conds = [x[2] for x in bc["items"]]
            for sc in sell_list:
                stage2_runs += 1
                res = bt.run(
                    df=is_df,
                    buy_conditions=buy_conds,
                    sell_conditions=sc["sell_conds"],
                    timeframe=timeframe,
                    stop_loss_pct=sc["stop_loss_pct"],
                    trailing_pct=sc["trailing_pct"],
                    config_name=f"[{pool_name}] MUA: {bc['label']} | BÁN: {sc['label']}",
                    vnindex_df=vni_df,
                    precomputed_cache=is_cache,
                    precomputed_env=is_env,
                )
                trades = res["total_trades"] + (1 if res["open_position"] else 0)
                if trades < min_trades or abs(res["mdd_pct"]) > 30.0:
                    continue
                pf_score = min(3.5, res["profit_factor"]) * 12.0
                score = res["roi_pct"] * 0.40 + pf_score - abs(res["mdd_pct"]) * 0.65
                is_cands.append({
                    "k": k,
                    "buy_label": bc["label"],
                    "sell_label": sc["label"],
                    "buy_items": bc["items"],
                    "buy_conds": buy_conds,
                    "sell_cfg": sc,
                    "is_res": res,
                    "score": round(score, 2),
                })

        is_cands.sort(key=lambda x: x["score"], reverse=True)
        top_k = is_cands[:10]

        validated_k: List[Dict[str, Any]] = []
        for cand in top_k:
            oos_res = bt.run(
                df=oos_df,
                buy_conditions=cand["buy_conds"],
                sell_conditions=cand["sell_cfg"]["sell_conds"],
                timeframe=timeframe,
                stop_loss_pct=cand["sell_cfg"]["stop_loss_pct"],
                trailing_pct=cand["sell_cfg"]["trailing_pct"],
                config_name="OOS",
                vnindex_df=vni_df,
                precomputed_cache=oos_cache,
                precomputed_env=oos_env,
            )
            plateau_pct = _run_full_plateau_check(
                bt, pool, is_df, vni_df, is_cache, is_env, cand["buy_items"], cand["sell_cfg"], timeframe
            )
            is_r = cand["is_res"]
            passes_all = (
                is_r["profit_factor"] >= 1.5
                and abs(is_r["mdd_pct"]) < 20.0
                and oos_res["roi_pct"] > 0.0
                and oos_res["profit_factor"] >= 1.3
                and plateau_pct >= 65.0
            )
            complexity_pen = max(0, k - 2) * 3.0
            winrate_val = is_r.get("winrate", is_r.get("win_rate_pct", 0.0))
            row_v = {
                "k": k,
                "pool": pool_name,
                "config": f"MUA: {cand['buy_label']} | BÁN: {cand['sell_label']}",
                "status": "PASS_3_STAGE" if passes_all else "WATCH_ONLY",
                "trades_is": int(is_r["total_trades"]),
                "winrate_is": round(float(winrate_val), 1),
                "pf_is": round(float(is_r["profit_factor"]), 2),
                "roi_is": round(float(is_r["roi_pct"]), 1),
                "bnh_is": round(float(is_r["bnh_roi_pct"]), 1),
                "mdd_is": round(float(is_r["mdd_pct"]), 1),
                "oos_roi": round(float(oos_res["roi_pct"]), 1),
                "oos_pf": round(float(oos_res["profit_factor"]), 2),
                "oos_mdd": round(float(oos_res["mdd_pct"]), 1),
                "plateau_pct": plateau_pct,
                "_rank_score": cand["score"] - complexity_pen + (1000.0 if passes_all else 0.0),
            }
            validated_k.append(row_v)

        validated_k.sort(key=lambda x: x["_rank_score"], reverse=True)
        best_k = validated_k[0] if validated_k else None
        if best_k:
            all_validated.append(dict(best_k))
            best_k_clean = {kk: vv for kk, vv in best_k.items() if kk != "_rank_score"}
        else:
            best_k_clean = None

        tier_results.append({
            "k": k,
            "generated_buy_combos": len(k_combos),
            "stage1_survived": len(survived_k),
            "stage2_backtested": stage2_runs,
            "best": best_k_clean,
        })

    all_validated.sort(key=lambda x: x["_rank_score"], reverse=True)
    best_overall = None
    if all_validated:
        best_overall = {kk: vv for kk, vv in all_validated[0].items() if kk != "_rank_score"}

    return {
        "symbol": sym,
        "exchange": ex.upper(),
        "pool": pool_name,
        "timeframe": timeframe,
        "candles": len(df),
        "tier_results": tier_results,
        "best_overall": best_overall,
    }


def run_vnstock_audit(
    symbols: List[str],
    timeframes: Tuple[str, ...] = ("1d", "1w"),
    sizes: Tuple[int, ...] = (1, 2, 3, 4),
    start_date: str = "2017-01-01",
) -> Dict[str, Any]:
    data_dir = BASE_DIR / "data"
    db = DatabaseManager(data_dir / "mis_quant.db")
    store = ParquetCandleStore(data_dir / "candles")
    fetcher = VnStockDataFetcher(db, store)

    rows: List[Dict[str, Any]] = []
    total_generated = 0
    total_stage2 = 0

    for tf in timeframes:
        fetcher.sync_symbol("hose", "VNINDEX", timeframe=tf, start_date=start_date, smart=True)
        vni_df = store.load_ohlcv("vnstock", "hose", "VNINDEX", tf)

        for raw_sym in symbols:
            sym = raw_sym.strip().upper()
            if not sym or sym == "VNINDEX":
                continue
            ex = fetcher.infer_exchange(sym, "hose")
            fetcher.sync_symbol(ex, sym, timeframe=tf, start_date=start_date, smart=True)
            df = store.load_ohlcv("vnstock", ex, sym, tf)

            for pool_name in ("VALUE_DIP", "TREND_MOMENTUM"):
                res = run_symbol_pool_sequential(sym, ex, pool_name, df, vni_df, tf, sizes=sizes)
                for tr in res["tier_results"]:
                    total_generated += tr["generated_buy_combos"]
                    total_stage2 += tr["stage2_backtested"]
                rows.append(res)

    return {
        "generated_at_vn": datetime.now(VN_TZ).strftime("%Y-%m-%d %H:%M:%S"),
        "start_date": start_date,
        "timeframes": list(timeframes),
        "sizes": list(sizes),
        "total_generated_buy_combos": total_generated,
        "total_stage2_backtested": total_stage2,
        "rows": rows,
    }


def export_reports(audit: Dict[str, Any], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "quant_audit_latest.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    fieldnames = [
        "symbol", "exchange", "pool", "timeframe", "candles", "k",
        "generated_buy_combos", "stage1_survived", "stage2_backtested",
        "status", "trades_is", "winrate_is", "pf_is", "roi_is", "bnh_is",
        "mdd_is", "oos_roi", "oos_pf", "oos_mdd", "plateau_pct", "config",
    ]
    with (out_dir / "quant_audit_latest.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in audit["rows"]:
            for tr in r["tier_results"]:
                b = tr.get("best") or {}
                writer.writerow({
                    "symbol": r["symbol"],
                    "exchange": r["exchange"],
                    "pool": r["pool"],
                    "timeframe": r["timeframe"],
                    "candles": r["candles"],
                    "k": tr["k"],
                    "generated_buy_combos": tr["generated_buy_combos"],
                    "stage1_survived": tr["stage1_survived"],
                    "stage2_backtested": tr["stage2_backtested"],
                    "status": b.get("status", "FAIL_FILTER"),
                    "trades_is": b.get("trades_is", ""),
                    "winrate_is": b.get("winrate_is", ""),
                    "pf_is": b.get("pf_is", ""),
                    "roi_is": b.get("roi_is", ""),
                    "bnh_is": b.get("bnh_is", ""),
                    "mdd_is": b.get("mdd_is", ""),
                    "oos_roi": b.get("oos_roi", ""),
                    "oos_pf": b.get("oos_pf", ""),
                    "oos_mdd": b.get("oos_mdd", ""),
                    "plateau_pct": b.get("plateau_pct", ""),
                    "config": b.get("config", ""),
                })

    lines = [
        f"# Báo cáo Kiểm định Tuần tự V2 - 2 Rổ Độc lập ({audit['generated_at_vn']} VN)",
        "",
        f"- **Phạm vi:** `{audit['start_date']} -> Nay` | Khung: `{','.join(audit['timeframes'])}` | Cấp `k={audit['sizes']}`",
        f"- **Tổng tổ hợp Mua đã sinh:** {audit['total_generated_buy_combos']} | **Đã backtest In-Sample 70%:** {audit['total_stage2_backtested']}",
        f"- **Chuẩn PASS_3_STAGE:** `PF >= 1.5`, `|MDD| < 20%`, `OOS ROI > 0%`, `OOS PF >= 1.3`, `Plateau >= 65%` (Mua & Bán).",
        "",
        "| Mã | Rổ | TF | k | Sinh/Lọt T1 | Test T2 | Trạng thái | Lệnh IS | PF IS | ROI IS | MDD IS | OOS ROI | OOS PF | Plateau |",
        "| :--- | :--- | :--- | ---: | :---: | ---: | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in audit["rows"]:
        for tr in r["tier_results"]:
            b = tr.get("best") or {}
            lines.append(
                f"| **{r['symbol']}** | {r['pool']} | {r['timeframe']} | k={tr['k']} | {tr['generated_buy_combos']}/{tr['stage1_survived']} | {tr['stage2_backtested']} | "
                f"{b.get('status', 'FAIL_FILTER')} | {b.get('trades_is', '--')} | {b.get('pf_is', '--')} | "
                f"{b.get('roi_is', '--')}% | {b.get('mdd_is', '--')}% | {b.get('oos_roi', '--')}% | {b.get('oos_pf', '--')} | {b.get('plateau_pct', '--')}% |"
            )
    lines.append("")
    lines.append("## Cấu hình Tối ưu Tốt nhất Toàn cục (Theo từng Mã & Rổ)")
    for r in audit["rows"]:
        bo = r.get("best_overall")
        if bo:
            lines.append(f"- **{r['symbol']} [{r['pool']} | {r['timeframe']} | k={bo['k']} | {bo['status']}]**: `{bo['config']}`")

    (out_dir / "quant_audit_latest.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Sequential V2 Quant Pipeline for MIS Quant Lab")
    parser.add_argument("--symbols", default="FPT,MBB,GMD,HPG,MWG")
    parser.add_argument("--timeframes", default="1d,1w")
    parser.add_argument("--sizes", default="1,2,3,4")
    parser.add_argument("--start-date", default="2017-01-01")
    args = parser.parse_args()

    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    tfs = tuple(t.strip().lower() for t in args.timeframes.split(",") if t.strip())
    sizes = tuple(int(x.strip()) for x in args.sizes.split(",") if x.strip())

    audit = run_vnstock_audit(symbols, timeframes=tfs, sizes=sizes, start_date=args.start_date)
    export_reports(audit, BASE_DIR / "reports")
    print(f"Done: {audit['total_stage2_backtested']} Stage-2 runs across {len(audit['rows'])} runs.")


if __name__ == "__main__":
    main()