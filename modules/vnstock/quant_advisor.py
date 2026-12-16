import copy
from typing import Any, Dict, List, Optional

import numpy as np


def _pct(vals: List[float], q: float, default: float = 0.0) -> float:
    if not vals:
        return default
    return float(np.percentile(vals, q * 100.0))


def _build_specs_from_params(params: Optional[Dict[str, Any]], base_req: Optional[Dict[str, Any]]) -> tuple:
    b_req = copy.deepcopy((base_req or {}).get("buy_specs") or {})
    s_req = copy.deepcopy((base_req or {}).get("sell_specs") or {})
    p = params or {}
    b = p.get("buy") or {}
    s = p.get("sell") or {}

    buy_specs: Dict[str, Any] = {}
    if b.get("buy_sepa_stage2"):
        buy_specs["buy_sepa_stage2"] = {"enabled": True}
    if b.get("buy_ema_cross"):
        ef, es = b["buy_ema_cross"]
        buy_specs["buy_ema_cross"] = {"enabled": True, "fast": {"enabled": True, "locked": True, "fixed": ef}, "slow": {"enabled": True, "locked": True, "fixed": es}}
    if b.get("buy_price_vs_ema") is not None:
        buy_specs["buy_price_vs_ema"] = {"enabled": True, "locked": True, "fixed": int(b["buy_price_vs_ema"]), "direction": b.get("buy_price_vs_ema_dir", "above")}
    for k in ("buy_rs_vni", "buy_52w_high", "buy_bb_width", "buy_cmf", "buy_adx", "buy_graham_disc", "buy_vol", "buy_rsi", "buy_rsi_gt", "buy_mfi", "buy_macd"):
        if b.get(k) is not None:
            buy_specs[k] = {"enabled": True, "locked": True, "fixed": b[k]}
    if not buy_specs:
        buy_specs = b_req

    sell_specs: Dict[str, Any] = {}
    if s.get("sell_ema_cross"):
        sef, ses = s["sell_ema_cross"]
        sell_specs["sell_ema_cross"] = {"enabled": True, "fast": {"enabled": True, "locked": True, "fixed": sef}, "slow": {"enabled": True, "locked": True, "fixed": ses}}
    for k in ("sell_price_below_ema", "sell_rsi_gt", "sell_macd_lt", "sell_trailing_pct", "sell_trailing_atr", "sell_stop_loss", "sell_take_profit"):
        if s.get(k) is not None:
            sell_specs[k] = {"enabled": True, "locked": True, "fixed": s[k]}
    if s.get("sell_tp_plan"):
        tp = s["sell_tp_plan"]
        sell_specs["sell_tp_plan"] = {"enabled": True, **tp}
    if not sell_specs:
        sell_specs = s_req

    return buy_specs, sell_specs


def analyze_vn_top_configs(top_results: List[Dict[str, Any]], current_request: Dict[str, Any]) -> Dict[str, Any]:
    if not top_results:
        return {"top_diagnostics": [], "proposals": []}

    diags = []
    for idx, r in enumerate(top_results[:10]):
        trades = r.get("trades") or []
        wins = [t for t in trades if float(t.get("pnl_pct") or 0) > 0]
        mfes = [float(t.get("mfe_pct") or 0) for t in trades if float(t.get("mfe_pct") or 0) > 1.0]
        maes = [abs(float(t.get("mae_pct") or 0)) for t in trades]
        win_maes = [abs(float(t.get("mae_pct") or 0)) for t in wins]
        givebacks = [max(0.0, float(t.get("mfe_pct") or 0) - float(t.get("pnl_pct") or 0)) for t in trades if float(t.get("mfe_pct") or 0) >= 8.0]

        mfe_p50 = round(_pct(mfes, 0.50, 8.0), 1)
        mfe_p75 = round(_pct(mfes, 0.75, 18.0), 1)
        mae_p80 = round(_pct(maes, 0.80, 7.0), 1)
        win_mae_p80 = round(_pct(win_maes, 0.80, 5.5), 1)
        avg_gb = round(sum(givebacks) / len(givebacks), 1) if givebacks else 0.0

        roi = float(r.get("roi_pct") or 0)
        bnh = float(r.get("bnh_roi_pct") or 0)
        mdd = float(r.get("mdd_pct") or 0)
        pf = float(r.get("profit_factor") or 0)
        wr = float(r.get("winrate") or 0)
        oos = r.get("oos_roi_pct")
        tplus_blk = int(r.get("tplus_blocked_count") or 0)

        overfit = bool(oos is not None and float(oos) < 0 and roi > 25.0)
        strengths = []
        weaknesses = []

        if roi > bnh:
            strengths.append(f"Thắng Buy & Hold +{roi - bnh:.1f}%.")
        if pf >= 1.5:
            strengths.append(f"Profit Factor khỏe ({pf:.2f}).")
        if abs(mdd) <= 20.0:
            strengths.append(f"Kiểm soát MDD tốt ({mdd:.1f}%).")
        if oos is not None and float(oos) > 0 and not overfit:
            strengths.append(f"Vượt kiểm chứng OOS 30% ({float(oos):+.1f}%).")
        if not strengths:
            strengths.append(f"Đạt {len(trades)} lệnh, Winrate {wr:.1f}%.")

        if overfit:
            weaknesses.append(f"Cảnh báo Overfit: cả kỳ {roi:+.1f}% nhưng 30% gần nhất âm {float(oos):.1f}%.")
        if abs(mdd) >= 28.0:
            weaknesses.append(f"MDD khá sâu ({mdd:.1f}%) đối với cổ phiếu.")
        if avg_gb >= 8.0:
            weaknesses.append(f"Trả lại lãi đỉnh TB {avg_gb:.1f}% (MFE phân vị 75% đạt +{mfe_p75:.1f}%).")
        if tplus_blk > 0:
            weaknesses.append(f"Có {tplus_blk} lần chạm điểm thoát khi hàng chưa về T+2.")
        if mae_p80 > 8.0:
            weaknesses.append(f"80% lệnh từng âm tới -{mae_p80:.1f}% (vượt chuẩn cắt lỗ -7% O'Neil).")
        if not weaknesses:
            weaknesses.append("Cấu trúc khá cân bằng; có thể tinh chỉnh nhẹ Trailing & lọc VNINDEX.")

        diags.append({
            "rank": idx + 1,
            "config_name": r.get("config_name", ""),
            "roi_pct": roi,
            "mdd_pct": mdd,
            "winrate": wr,
            "pf": pf,
            "total_trades": len(trades),
            "oos_roi_pct": oos,
            "overfit_warning": overfit,
            "mfe_p50": mfe_p50,
            "mfe_p75": mfe_p75,
            "mae_p80": mae_p80,
            "win_mae_p80": win_mae_p80,
            "tplus_blocked_count": tplus_blk,
            "strengths": strengths,
            "weaknesses": weaknesses,
        })

    anchor = top_results[0]
    d0 = diags[0]
    base_b, base_s = _build_specs_from_params(anchor.get("params"), current_request)

    # 3 phương án đề xuất vòng tiếp theo
    proposals = []

    # 1. An toàn (Chuẩn O'Neil -6%..-7% + Lọc VNINDEX > EMA200)
    b1 = copy.deepcopy(base_b)
    s1 = copy.deepcopy(base_s)
    sl_safe = round(min(7.0, max(5.0, d0["win_mae_p80"] + 1.0)), 1)
    s1["sell_stop_loss"] = {"enabled": True, "locked": True, "fixed": sl_safe}
    s1["sell_trailing_pct"] = {"enabled": True, "locked": True, "fixed": 6.0}
    req1 = copy.deepcopy(current_request)
    req1["sizing_mode"] = "adaptive_vni"
    req1["require_vni_uptrend"] = True
    req1["buy_specs"] = b1
    req1["sell_specs"] = s1
    proposals.append({
        "id": "safe",
        "title": "Phương án 1: An toàn (Chuẩn O'Neil)",
        "tag": "Khuyên dùng phòng thủ",
        "why": f"Giới hạn lỗ tối đa -{sl_safe}% (theo MAE 80% lệnh thắng là -{d0['win_mae_p80']}%) và chỉ mua khi VNINDEX > EMA(200).",
        "diffs": [
            {"param": "Stop Loss", "before": str(base_s.get("sell_stop_loss", {}).get("fixed", "Chưa bật")), "after": f"-{sl_safe}%"},
            {"param": "Trailing Stop", "before": str(base_s.get("sell_trailing_pct", {}).get("fixed", "Chưa bật")), "after": "-6.0%"},
            {"param": "Lọc VNINDEX", "before": "Tùy chọn", "after": "Bắt buộc VNINDEX > EMA200"},
        ],
        "request": req1,
    })

    # 2. Cân bằng (Chốt lời từng phần theo MFE thực tế)
    b2 = copy.deepcopy(base_b)
    s2 = copy.deepcopy(base_s)
    tp1 = round(max(8.0, min(20.0, d0["mfe_p50"])), 1)
    tp2 = round(max(tp1 + 8.0, min(40.0, d0["mfe_p75"])), 1)
    s2["sell_tp_plan"] = {"enabled": True, "tp1_pct": tp1, "tp1_vol": 50, "tp2_pct": tp2, "tp2_vol": 30, "tp3_trail_pct": 7.0}
    s2["sell_stop_loss"] = {"enabled": True, "locked": True, "fixed": 7.0}
    req2 = copy.deepcopy(current_request)
    req2["sizing_mode"] = "adaptive_vni"
    req2["buy_specs"] = b2
    req2["sell_specs"] = s2
    proposals.append({
        "id": "balanced",
        "title": "Phương án 2: Cân bằng (Chốt theo MFE)",
        "tag": "Tối ưu Lãi/Lỗ",
        "why": f"50% lệnh từng đạt +{d0['mfe_p50']}% và 25% lệnh vọt trên +{d0['mfe_p75']}%. Chia chốt 50% ở +{tp1}%, 30% ở +{tp2}% và thả Trailing -7%.",
        "diffs": [
            {"param": "Kế hoạch TP", "before": "Thoát 1 lần", "after": f"TP1 +{tp1}% / TP2 +{tp2}% / Trail -7%"},
            {"param": "Stop Loss", "before": str(base_s.get("sell_stop_loss", {}).get("fixed", "Chưa bật")), "after": "-7.0%"},
        ],
        "request": req2,
    })

    # 3. Tăng trưởng (Stan Weinstein gồng sóng)
    b3 = copy.deepcopy(base_b)
    s3 = copy.deepcopy(base_s)
    s3.pop("sell_tp_plan", None)
    s3["sell_trailing_pct"] = {"enabled": True, "locked": True, "fixed": 8.0}
    s3["sell_stop_loss"] = {"enabled": True, "locked": True, "fixed": 7.0}
    req3 = copy.deepcopy(current_request)
    req3["sizing_mode"] = "compound_100"
    req3["require_vni_uptrend"] = False
    req3["buy_specs"] = b3
    req3["sell_specs"] = s3
    proposals.append({
        "id": "growth",
        "title": "Phương án 3: Gồng Sóng Lớn (Weinstein)",
        "tag": "Tối đa hóa ROI",
        "why": "Bỏ chốt lời cứng, dùng 100% NAV kèm Trailing -8% để ăn trọn các siêu sóng 3–6 tháng trên cổ phiếu dẫn dắt.",
        "diffs": [
            {"param": "Đi vốn", "before": current_request.get("sizing_mode", "compound_100"), "after": "100% NAV"},
            {"param": "Trailing Stop", "before": str(base_s.get("sell_trailing_pct", {}).get("fixed", "Chưa bật")), "after": "-8.0%"},
        ],
        "request": req3,
    })

    return {"top_diagnostics": diags, "proposals": proposals}
