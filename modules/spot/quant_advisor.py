from copy import deepcopy
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple


def _parse_dt(ts_str: str):
    try:
        return datetime.strptime(str(ts_str)[:19], "%Y-%m-%d %H:%M:%S")
    except Exception:
        return None


def _percentile(values: List[float], q: float, default: float = 0.0) -> float:
    if not values:
        return default
    s = sorted(float(v) for v in values)
    if len(s) == 1:
        return s[0]
    pos = (len(s) - 1) * max(0.0, min(1.0, q))
    lo = int(pos)
    hi = min(len(s) - 1, lo + 1)
    frac = pos - lo
    return s[lo] * (1.0 - frac) + s[hi] * frac


def _build_single_specs_from_params(
    params: Optional[Dict[str, Any]],
    current_request: Dict[str, Any],
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """
    Chuyển params thực tế của 1 cấu hình cụ thể (từ result['params']) thành
    buy_specs / sell_specs khóa cố định để tối ưu chính xác trên cấu hình đó.
    """
    if not params or not isinstance(params, dict):
        return (
            deepcopy(current_request.get("buy_specs") or {}),
            deepcopy(current_request.get("sell_specs") or {}),
        )

    b = params.get("buy") or {}
    s = params.get("sell") or {}
    orig_buy = current_request.get("buy_specs") or {}
    orig_sell = current_request.get("sell_specs") or {}

    buy_specs: Dict[str, Any] = {}
    if b.get("buy_ema_cross"):
        ef, es = b["buy_ema_cross"]
        buy_specs["buy_ema_cross"] = {
            "enabled": True,
            "isPair": True,
            "fast": {"locked": True, "fixed": int(ef)},
            "slow": {"locked": True, "fixed": int(es)},
        }
    if b.get("buy_price_ema") is not None:
        base_pe = deepcopy(orig_buy.get("buy_price_ema") or {})
        base_pe.update({
            "enabled": True,
            "locked": True,
            "fixed": int(b["buy_price_ema"]),
            "direction": base_pe.get("direction", "below"),
        })
        buy_specs["buy_price_ema"] = base_pe
    if b.get("buy_rsi") is not None:
        buy_specs["buy_rsi"] = {"enabled": True, "locked": True, "fixed": float(b["buy_rsi"])}
    if b.get("buy_rsi_div") is not None:
        buy_specs["buy_rsi_div"] = {"enabled": True, "locked": True, "fixed": int(b["buy_rsi_div"])}
    if b.get("buy_vol") is not None:
        buy_specs["buy_vol"] = {"enabled": True, "locked": True, "fixed": float(b["buy_vol"])}
    if b.get("buy_macd") is not None:
        buy_specs["buy_macd"] = {"enabled": True, "locked": True, "fixed": float(b["buy_macd"])}
    if b.get("buy_mfi") is not None:
        buy_specs["buy_mfi"] = {"enabled": True, "locked": True, "fixed": float(b["buy_mfi"])}
    if b.get("buy_bb") is not None:
        buy_specs["buy_bb"] = {"enabled": True, "locked": True, "fixed": float(b["buy_bb"])}

    if not buy_specs:
        buy_specs = deepcopy(orig_buy)

    sell_specs: Dict[str, Any] = {}
    if s.get("sell_ema_cross"):
        sef, ses = s["sell_ema_cross"]
        sell_specs["sell_ema_cross"] = {
            "enabled": True,
            "isPair": True,
            "fast": {"locked": True, "fixed": int(sef)},
            "slow": {"locked": True, "fixed": int(ses)},
        }
    if s.get("sell_rsi_gt") is not None:
        sell_specs["sell_rsi_gt"] = {"enabled": True, "locked": True, "fixed": float(s["sell_rsi_gt"])}
    if s.get("sell_rsi_div") is not None:
        sell_specs["sell_rsi_div"] = {"enabled": True, "locked": True, "fixed": int(s["sell_rsi_div"])}
    if s.get("sell_macd_lt") is not None:
        sell_specs["sell_macd_lt"] = {"enabled": True, "locked": True, "fixed": float(s["sell_macd_lt"])}
    if s.get("sell_bb_gt") is not None:
        sell_specs["sell_bb_gt"] = {"enabled": True, "locked": True, "fixed": float(s["sell_bb_gt"])}
    if s.get("sell_trailing_atr") is not None:
        sell_specs["sell_trailing_atr"] = {"enabled": True, "locked": True, "fixed": float(s["sell_trailing_atr"])}
    if s.get("sell_trailing_pct") is not None:
        sell_specs["sell_trailing_pct"] = {"enabled": True, "locked": True, "fixed": float(s["sell_trailing_pct"])}
    if s.get("sell_stop_loss") is not None:
        sell_specs["sell_stop_loss"] = {"enabled": True, "locked": True, "fixed": float(s["sell_stop_loss"])}
    if s.get("sell_take_profit") is not None:
        sell_specs["sell_take_profit"] = {"enabled": True, "locked": True, "fixed": float(s["sell_take_profit"])}
    if s.get("sell_tp_plan"):
        tp_p = deepcopy(s["sell_tp_plan"])
        tp_p["enabled"] = True
        tp_p["isTpPlan"] = True
        sell_specs["sell_tp_plan"] = tp_p

    if not sell_specs:
        sell_specs = deepcopy(orig_sell)

    return buy_specs, sell_specs


def diagnose_single_config(
    result: Dict[str, Any],
    current_request: Dict[str, Any],
    rank: int = 1,
) -> Dict[str, Any]:
    """
    Chẩn đoán chi tiết Ưu điểm / Nhược điểm của 1 cấu hình dựa trên:
    - Phân vị MFE/MAE thực tế của từng lệnh
    - Tái gia nhập sớm < 72h sau cắt lỗ (bắt dao rơi)
    - Sụt giảm tại Pha 2 Downtrend (Halving)
    - Độ lệch In-Sample vs Out-of-Sample (OOS) để phát hiện Overfit
    """
    trades: List[Dict[str, Any]] = result.get("trades") or []
    cycle_stats: List[Dict[str, Any]] = result.get("cycle_stats") or []

    roi_pct = float(result.get("roi_pct") or 0.0)
    mdd_pct = float(result.get("mdd_pct") or 0.0)
    pf = float(result.get("profit_factor") or 0.0)
    winrate = float(result.get("winrate_pct") or 0.0)
    bnh_roi = float(result.get("bnh_roi_pct") or 0.0)
    oos_roi = result.get("oos_roi_pct")
    oos_mdd = result.get("oos_mdd_pct")

    win_trades = [t for t in trades if float(t.get("pnl_pct") or 0.0) > 0]
    loss_trades = [t for t in trades if float(t.get("pnl_pct") or 0.0) <= 0]

    pos_mfes = [float(t.get("mfe_pct") or 0.0) for t in trades if float(t.get("mfe_pct") or 0.0) > 5.0]
    givebacks = [
        max(0.0, float(t.get("mfe_pct") or 0.0) - float(t.get("pnl_pct") or 0.0))
        for t in trades
        if float(t.get("mfe_pct") or 0.0) >= 25.0
    ]
    all_maes = [abs(float(t.get("mae_pct") or 0.0)) for t in trades if t.get("mae_pct") is not None]
    win_maes = [abs(float(t.get("mae_pct") or 0.0)) for t in win_trades if t.get("mae_pct") is not None]

    mfe_p50 = round(_percentile(pos_mfes, 0.50, 40.0), 1)
    mfe_p65 = round(_percentile(pos_mfes, 0.65, 80.0), 1)
    mfe_p85 = round(_percentile(pos_mfes, 0.85, 160.0), 1)
    giveback_p70 = round(_percentile(givebacks, 0.70, 0.0), 1)
    avg_giveback = round(sum(givebacks) / len(givebacks), 1) if givebacks else 0.0
    mae_p80 = round(_percentile(all_maes, 0.80, 15.0), 1)
    win_mae_p80 = round(_percentile(win_maes, 0.80, 12.0), 1)

    rapid_reentries = 0
    for idx in range(1, len(trades)):
        prev_t = trades[idx - 1]
        cur_t = trades[idx]
        prev_reason = str(prev_t.get("exit_reason") or "")
        if float(prev_t.get("pnl_pct") or 0.0) < 0 or "Trailing" in prev_reason or "Stop" in prev_reason:
            dt_exit = _parse_dt(prev_t.get("exit_time", ""))
            dt_entry = _parse_dt(cur_t.get("entry_time", ""))
            if dt_exit and dt_entry:
                gap_hours = (dt_entry - dt_exit).total_seconds() / 3600.0
                if gap_hours <= 72.0 and float(cur_t.get("pnl_pct") or 0.0) < 0:
                    rapid_reentries += 1

    worst_p2_roi = 0.0
    worst_p2_mdd = 0.0
    for cyc in cycle_stats:
        for ph in cyc.get("phases") or []:
            ph_name = str(ph.get("label") or ph.get("name") or "")
            if "Downtrend" in ph_name:
                p_roi = ph.get("strategy_roi_pct") if ph.get("strategy_roi_pct") is not None else ph.get("strat_roi")
                p_mdd = ph.get("mdd_pct") if ph.get("mdd_pct") is not None else ph.get("strat_mdd")
                worst_p2_roi = min(worst_p2_roi, float(p_roi or 0.0))
                worst_p2_mdd = min(worst_p2_mdd, float(p_mdd or 0.0))

    # Kiểm tra rủi ro Overfit IS vs OOS
    overfit_warning = False
    overfit_reason = ""
    if oos_roi is not None:
        oos_r = float(oos_roi)
        if oos_r < 0 and roi_pct > 40.0:
            overfit_warning = True
            overfit_reason = f"Lệch In-Sample vs OOS: Tổng kỳ lãi {roi_pct:+.1f}% nhưng 30% gần nhất (OOS) âm {oos_r:.1f}%."
        elif oos_mdd is not None and abs(float(oos_mdd)) > max(45.0, abs(mdd_pct) * 1.15) and oos_r < 5.0:
            overfit_warning = True
            overfit_reason = f"OOS yếu: 30% dữ liệu gần nhất MDD tới {float(oos_mdd):.1f}% trong khi ROI chỉ {oos_r:+.1f}%."

    strengths: List[str] = []
    weaknesses: List[str] = []

    # Ưu điểm
    if roi_pct > bnh_roi:
        strengths.append(f"Vượt Buy & Hold +{roi_pct - bnh_roi:.1f}% (ROI {roi_pct:+.1f}% vs {bnh_roi:+.1f}%).")
    if pf >= 1.8:
        strengths.append(f"Profit Factor khỏe ({pf:.2f} ≥ 1.8), kỳ vọng dương bền.")
    elif pf >= 1.3:
        strengths.append(f"Profit Factor ổn ({pf:.2f}).")
    if winrate >= 55.0:
        strengths.append(f"Tỷ lệ thắng cao ({winrate:.1f}%).")
    if abs(mdd_pct) <= 30.0:
        strengths.append(f"Kiểm soát sụt giảm tốt (MDD {mdd_pct:.1f}%).")
    if oos_roi is not None and float(oos_roi) > 0 and not overfit_warning:
        strengths.append(f"Vượt kiểm chứng Out-of-Sample 30% gần nhất ({float(oos_roi):+.1f}%).")
    if pos_mfes and giveback_p70 <= 20.0:
        strengths.append(f"Giữ lãi đỉnh khá tốt (phần lớn lệnh chỉ hồi ≤ {giveback_p70:.1f}% từ đỉnh).")
    if not strengths:
        strengths.append(f"Đạt chuẩn lọc với {len(trades)} lệnh và PF {pf:.2f}.")

    # Nhược điểm
    if overfit_warning:
        weaknesses.append(f"Nguy cơ Overfit: {overfit_reason}")
    if abs(mdd_pct) >= 40.0 or worst_p2_roi <= -25.0:
        weaknesses.append(
            f"Rủi ro sụt giảm sâu: MDD chung {mdd_pct:.1f}%, Pha 2 Downtrend từng lỗ {worst_p2_roi:.1f}%."
        )
    if avg_giveback >= 30.0 or giveback_p70 >= 35.0:
        weaknesses.append(
            f"Lỗ rò ở Đỉnh (MFE): Lệnh thắng đạt MFE phân vị 65%–85% là +{mfe_p65:.0f}%..+{mfe_p85:.0f}% nhưng bị trả lại TB {avg_giveback:.1f}%."
        )
    if rapid_reentries > 0:
        weaknesses.append(
            f"Bắt dao rơi sớm: Có {rapid_reentries} lệnh thua vào lại trong vòng 72h ngay sau khi vừa đóng lệnh lỗ."
        )
    if winrate < 40.0 and len(trades) >= 5:
        weaknesses.append(
            f"Tỷ lệ thắng thấp ({winrate:.1f}%): Tín hiệu Mua dễ dính nhiễu hoặc vào quá sớm (MAE 80% lệnh ở mức -{mae_p80:.1f}%)."
        )
    elif len(loss_trades) >= 3 and mae_p80 >= 20.0:
        weaknesses.append(f"Chịu âm sâu khi sai hướng (80% lệnh từng âm tới -{mae_p80:.1f}%).")

    buy_specs, sell_specs = _build_single_specs_from_params(result.get("params"), current_request)
    has_protection = any(
        sell_specs.get(k, {}).get("enabled")
        for k in ("sell_stop_loss", "sell_trailing_pct", "sell_trailing_atr", "sell_tp_plan")
    )
    if not has_protection:
        weaknesses.append("Chưa bật lớp bảo vệ vốn (Trailing Stop / Stop Loss / TP nhiều mốc).")

    if not weaknesses:
        weaknesses.append("Chưa thấy khuyết điểm nghiêm trọng; có thể tinh chỉnh nhẹ Cooldown & TP theo phân vị để kiểm chứng thêm.")

    # Verdict ngắn gọn
    if overfit_warning:
        verdict = "Cảnh báo Overfit OOS — ưu tiên phương án An toàn hoặc chuyển sang cấu hình khác ổn định hơn."
    elif abs(mdd_pct) >= 45.0:
        verdict = "MDD còn cao — nên bật Đi vốn Thích ứng Chu kỳ + Cooldown để hạ sụt giảm trước."
    elif avg_giveback >= 30.0:
        verdict = "Lãi đỉnh bị trả lại nhiều — nên khóa lãi bằng TP nhiều mốc theo phân vị MFE thực tế."
    elif winrate < 40.0:
        verdict = "Winrate thấp — nên thêm Cooldown lọc nhiễu hoặc thu gọn Trailing/Stop theo MAE."
    else:
        verdict = "Nền tảng tốt — phù hợp chạy tối ưu vòng tiếp theo để nâng PF và giữ OOS."

    strength_tags: List[str] = []
    if roi_pct > bnh_roi:
        strength_tags.append(f"+Vượt Hold +{(roi_pct - bnh_roi):.0f}%")
    if pf >= 1.5:
        strength_tags.append(f"+PF {pf:.2f}")
    if winrate >= 55.0:
        strength_tags.append(f"+Win {winrate:.0f}%")
    if abs(mdd_pct) <= 30.0:
        strength_tags.append(f"+MDD {mdd_pct:.0f}%")
    if oos_roi is not None and float(oos_roi) > 0 and not overfit_warning:
        strength_tags.append(f"+OOS +{float(oos_roi):.0f}%")
    if not strength_tags:
        strength_tags.append(f"+{len(trades)} lệnh")

    weakness_tags: List[str] = []
    if overfit_warning:
        weakness_tags.append("⚠️ Overfit OOS")
    if abs(mdd_pct) >= 40.0 or worst_p2_roi <= -25.0:
        weakness_tags.append(f"-MDD {mdd_pct:.0f}%")
    if avg_giveback >= 30.0 or giveback_p70 >= 35.0:
        weakness_tags.append(f"-Rò đỉnh {avg_giveback:.0f}%")
    if rapid_reentries > 0:
        weakness_tags.append(f"-Bắt đáy <72h ({rapid_reentries})")
    if winrate < 40.0 and len(trades) >= 5:
        weakness_tags.append(f"-Win thấp {winrate:.0f}%")
    if not has_protection:
        weakness_tags.append("-Thiếu SL/Trail")

    return {
        "rank": rank,
        "config_name": result.get("config_name", f"Cấu hình #{rank}"),
        "entry_logic": result.get("entry_logic", ""),
        "exit_logic": result.get("exit_logic", ""),
        "strength_tags": strength_tags,
        "weakness_tags": weakness_tags,
        "metrics": {
            "roi_pct": round(roi_pct, 2),
            "mdd_pct": round(mdd_pct, 2),
            "profit_factor": round(pf, 2),
            "winrate_pct": round(winrate, 1),
            "trades_count": len(trades),
            "oos_roi_pct": round(float(oos_roi), 2) if oos_roi is not None else None,
            "oos_mdd_pct": round(float(oos_mdd), 2) if oos_mdd is not None else None,
            "mfe_p50": mfe_p50,
            "mfe_p65": mfe_p65,
            "mfe_p85": mfe_p85,
            "mae_p80": mae_p80,
            "win_mae_p80": win_mae_p80,
            "avg_giveback": avg_giveback,
            "rapid_reentries": rapid_reentries,
            "worst_p2_roi": round(worst_p2_roi, 1),
        },
        "overfit_warning": overfit_warning,
        "strengths": strengths,
        "weaknesses": weaknesses,
        "verdict": verdict,
        "params": result.get("params"),
    }


def _build_three_proposals(
    anchor_result: Dict[str, Any],
    anchor_diag: Dict[str, Any],
    current_request: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """
    Sinh 3 phương án tối ưu dựa trên phân vị MFE/MAE thực tế của cấu hình gốc:
    - Phương án A (An toàn): Giảm MDD, bảo vệ vốn ở Pha Downtrend
    - Phương án B (Cân bằng): Khóa lãi theo phân vị MFE + lọc bắt dao rơi
    - Phương án C (Tăng trưởng): Tối đa ROI cho sóng lớn, chỉ chặn chuỗi thua liên tiếp
    """
    timeframe = str(current_request.get("timeframe") or "4h").lower()
    default_cd_by_tf = {"1h": 24, "4h": 12, "1d": 4, "1w": 2}
    base_cd = default_cd_by_tf.get(timeframe, 12)
    cur_cd = int(current_request.get("cooldown_bars") or 0)

    m = anchor_diag["metrics"]
    mfe_p65 = max(25.0, float(m.get("mfe_p65") or 60.0))
    mfe_p85 = max(mfe_p65 + 25.0, float(m.get("mfe_p85") or 140.0))
    win_mae_p80 = max(6.0, min(30.0, float(m.get("win_mae_p80") or 15.0)))

    base_buy_specs, base_sell_specs = _build_single_specs_from_params(
        anchor_result.get("params"),
        current_request,
    )

    def _make_base_req() -> Dict[str, Any]:
        req = deepcopy(current_request)
        req["buy_specs"] = deepcopy(base_buy_specs)
        req["sell_specs"] = deepcopy(base_sell_specs)
        req["combo_mode"] = "all"
        req["sell_combo_mode"] = "all"
        return req

    # --- Phương án A: An toàn (Giảm MDD) ---
    req_a = _make_base_req()
    changes_a: List[str] = []
    req_a["sizing_mode"] = "adaptive_cycle"
    changes_a.append("Đi vốn: Thích ứng Chu kỳ (30% NAV ở Pha 2 Downtrend, 100% ở các pha khác).")
    cd_a = base_cd if cur_cd == 0 else min(60, cur_cd + max(4, base_cd // 2))
    req_a["cooldown_bars"] = cd_a
    changes_a.append(f"Cooldown: Nghỉ {cd_a} nến {timeframe.upper()} sau mỗi lần đóng lệnh.")

    sl_a = round(max(8.0, min(22.0, win_mae_p80 * 1.15)), 1)
    trail_a = round(max(14.0, min(24.0, win_mae_p80 * 1.25)), 1)
    req_a["sell_specs"]["sell_trailing_pct"] = {
        "label": "Trailing Stop % (Giảm X% từ đỉnh)",
        "enabled": True,
        "locked": True,
        "fixed": trail_a,
    }
    req_a["sell_specs"]["sell_stop_loss"] = {
        "label": "Cắt lỗ (Stop Loss %)",
        "enabled": True,
        "locked": True,
        "fixed": sl_a,
    }
    changes_a.append(f"Bảo vệ kép theo phân vị MAE: Stop Loss -{sl_a:g}% + Trailing -{trail_a:g}% từ đỉnh.")

    # --- Phương án B: Cân bằng (Khóa lãi theo phân vị MFE & nâng PF) ---
    req_b = _make_base_req()
    changes_b: List[str] = []
    req_b["sizing_mode"] = "adaptive_cycle"
    changes_b.append("Đi vốn: Thích ứng Chu kỳ để giữ vững lợi nhuận qua mùa Downtrend.")
    cd_b = max(4, base_cd // 2) if cur_cd == 0 else min(48, cur_cd + max(2, base_cd // 3))
    req_b["cooldown_bars"] = cd_b
    changes_b.append(f"Cooldown: Nghỉ {cd_b} nến {timeframe.upper()} lọc nhiễu vào lại sớm.")

    tp1_b = int(round(mfe_p65 / 5.0) * 5)
    tp2_b = int(round(mfe_p85 / 5.0) * 5)
    if tp2_b <= tp1_b:
        tp2_b = tp1_b + 30
    trail_b = int(round(max(15.0, min(25.0, win_mae_p80 * 1.3))))
    req_b["sell_specs"]["sell_tp_plan"] = {
        "label": "Chốt lời Nhiều Mốc (TP1 / TP2 / TP3 Trailing %)",
        "isTpPlan": True,
        "enabled": True,
        "tp1_pct": tp1_b,
        "tp1_vol": 35,
        "tp2_pct": tp2_b,
        "tp2_vol": 35,
        "tp3_trail_pct": trail_b,
    }
    changes_b.append(
        f"Chốt lời Nhiều Mốc theo phân vị MFE thực tế: TP1 +{tp1_b}% (35% KL) / TP2 +{tp2_b}% (35% KL) / phần dư Trail -{trail_b}%."
    )

    # --- Phương án C: Tăng trưởng (Tối đa ROI sóng lớn) ---
    req_c = _make_base_req()
    changes_c: List[str] = []
    req_c["sizing_mode"] = "compound_100"
    changes_c.append("Đi vốn: Lãi kép 100% NAV để tối đa sức bật ở sóng tăng.")
    cd_c = max(3, base_cd // 3) if cur_cd == 0 else cur_cd
    req_c["cooldown_bars"] = cd_c
    changes_c.append(f"Cooldown nhẹ {cd_c} nến {timeframe.upper()} tránh khớp trùng ngay nến sau.")
    tp1_c = int(round((mfe_p65 * 1.25) / 5.0) * 5)
    tp2_c = int(round((mfe_p85 * 1.35) / 5.0) * 5)
    if tp2_c <= tp1_c:
        tp2_c = tp1_c + 40
    trail_c = int(round(max(20.0, min(32.0, win_mae_p80 * 1.5))))
    req_c["sell_specs"]["sell_tp_plan"] = {
        "label": "Chốt lời Nhiều Mốc (TP1 / TP2 / TP3 Trailing %)",
        "isTpPlan": True,
        "enabled": True,
        "tp1_pct": tp1_c,
        "tp1_vol": 25,
        "tp2_pct": tp2_c,
        "tp2_vol": 25,
        "tp3_trail_pct": trail_c,
    }
    changes_c.append(
        f"Gồng sóng lớn (chốt ít ở đầu sóng): TP1 +{tp1_c}% (25% KL) / TP2 +{tp2_c}% (25% KL) / 50% còn lại Trail -{trail_c}%."
    )

    cur_sz = str(current_request.get("sizing_mode") or "compound_100")
    sz_label = {"compound_100": "100% NAV", "adaptive_cycle": "Chu kỳ 30/100%", "fixed_amount": "Cố định $", "pct_or_cap": "% NAV/Trần"}.get(cur_sz, cur_sz)
    cur_exit_lbl = str(anchor_result.get("exit_logic") or "Chưa đặt TP nhiều mốc")
    if len(cur_exit_lbl) > 36:
        cur_exit_lbl = cur_exit_lbl[:34] + "…"

    diffs_a = [
        {"label": "Đi vốn", "before": sz_label, "after": "Chu kỳ 30/100%"},
        {"label": "Cooldown", "before": f"{cur_cd} nến", "after": f"{cd_a} nến {timeframe.upper()}"},
        {"label": "Bảo vệ vốn", "before": cur_exit_lbl, "after": f"SL -{sl_a:g}% + Trail -{trail_a:g}%"},
    ]
    diffs_b = [
        {"label": "Đi vốn", "before": sz_label, "after": "Chu kỳ 30/100%"},
        {"label": "Cooldown", "before": f"{cur_cd} nến", "after": f"{cd_b} nến {timeframe.upper()}"},
        {"label": "Chốt lời", "before": cur_exit_lbl, "after": f"TP1 +{tp1_b}% / TP2 +{tp2_b}% / Trail -{trail_b}%"},
    ]
    diffs_c = [
        {"label": "Đi vốn", "before": sz_label, "after": "100% NAV (Lãi kép)"},
        {"label": "Cooldown", "before": f"{cur_cd} nến", "after": f"{cd_c} nến {timeframe.upper()}"},
        {"label": "Chốt lời", "before": cur_exit_lbl, "after": f"TP1 +{tp1_c}% / TP2 +{tp2_c}% / Trail -{trail_c}%"},
    ]

    return [
        {
            "id": "safe",
            "title": "Phương án A — An toàn (Hạ MDD)",
            "badge": "Bảo vệ vốn",
            "why": f"Chọn phương án này vì 80% lệnh thắng có MAE chỉ quanh -{win_mae_p80:.1f}%, nên đặt SL -{sl_a:g}% + Trail -{trail_a:g}% giúp cắt lỗ sớm mà ít quét nhầm lệnh tốt; đồng thời giảm vốn còn 30% ở Pha 2 Downtrend và nghỉ {cd_a} nến để tránh {m.get('rapid_reentries', 0)} lần bắt dao rơi <72h.",
            "diffs": diffs_a,
            "changes": changes_a,
            "refined_payload": req_a,
        },
        {
            "id": "balanced",
            "title": "Phương án B — Cân bằng (Nâng PF)",
            "badge": "Khuyên dùng",
            "why": f"Chọn phương án này vì phân vị MFE thực tế của chính dữ liệu này đạt +{mfe_p65:.0f}% (65%) và +{mfe_p85:.0f}% (85%), trong khi lãi đang bị trả lại TB {m.get('avg_giveback', 0):.1f}%. Chốt 35% ở +{tp1_b}% và 35% ở +{tp2_b}% giúp khóa lợi nhuận đỉnh mà vẫn giữ 30% gồng tiếp.",
            "diffs": diffs_b,
            "changes": changes_b,
            "refined_payload": req_b,
        },
        {
            "id": "growth",
            "title": "Phương án C — Tăng trưởng (Tối đa ROI)",
            "badge": "Gồng sóng",
            "why": f"Chọn phương án này khi bạn chấp nhận MDD cao hơn để tối đa lãi kép 100% NAV: nới mốc TP lên +{tp1_c}% / +{tp2_c}% (chỉ chốt 25% mỗi mốc) và giữ 50% khối lượng chạy theo Trail -{trail_c}%, chỉ dùng Cooldown {cd_c} nến để lọc nhiễu.",
            "diffs": diffs_c,
            "changes": changes_c,
            "refined_payload": req_c,
        },
    ]


def analyze_top_configs(
    results: List[Dict[str, Any]],
    current_request: Dict[str, Any],
    anchor_index: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Phân tích toàn bộ Top 10 cấu hình tốt nhất từ Màn 2:
    1. Xuất bảng chẩn đoán Ưu/Nhược điểm chi tiết cho từng cấu hình.
    2. Chọn cấu hình gốc tốt nhất (hoặc theo anchor_index người dùng chọn) và đề xuất 3 phương án tối ưu.
    """
    top_items = (results or [])[:10]
    diagnostics = [
        diagnose_single_config(item, current_request, rank=i + 1)
        for i, item in enumerate(top_items)
    ]

    if not diagnostics:
        return {
            "total_analyzed": 0,
            "anchor_index": 0,
            "config_diagnostics": [],
            "proposals": [],
        }

    if anchor_index is not None and 0 <= anchor_index < len(top_items):
        chosen_idx = anchor_index
    else:
        # Ưu tiên cấu hình hạng cao nhất không dính cảnh báo Overfit
        non_overfit = [i for i, d in enumerate(diagnostics) if not d["overfit_warning"]]
        chosen_idx = non_overfit[0] if non_overfit else 0

    proposals = _build_three_proposals(
        top_items[chosen_idx],
        diagnostics[chosen_idx],
        current_request,
    )

    chosen_diag = diagnostics[chosen_idx]
    if anchor_index is not None:
        why_anchor = f"Bạn đang chọn cấu hình #{chosen_diag['rank']} ({chosen_diag['config_name']}) làm gốc tối ưu."
    elif chosen_idx > 0:
        why_anchor = (
            f"Hệ thống bỏ qua #1 vì dính cảnh báo Overfit OOS và chọn #{chosen_diag['rank']} "
            f"({chosen_diag['config_name']}) làm gốc nhờ giữ được kiểm chứng 30% gần nhất ổn định (PF {chosen_diag['metrics']['profit_factor']:.2f})."
        )
    else:
        why_anchor = (
            f"Chọn #1 ({chosen_diag['config_name']}) làm gốc vì đứng đầu điểm tổng hợp "
            f"(ROI {chosen_diag['metrics']['roi_pct']:+.1f}%, PF {chosen_diag['metrics']['profit_factor']:.2f}) và vượt kiểm chứng OOS ổn định."
        )

    return {
        "total_analyzed": len(diagnostics),
        "anchor_index": chosen_idx,
        "anchor_name": chosen_diag["config_name"],
        "why_anchor": why_anchor,
        "config_diagnostics": diagnostics,
        "proposals": proposals,
    }


def analyze_and_refine(result: Dict[str, Any], current_request: Dict[str, Any]) -> Dict[str, Any]:
    """
    Giữ tương thích API phân tích 1 cấu hình đơn lẻ (Màn 3 hoặc kiểm thử nhanh):
    trả về findings, changes và refined_payload theo phương án Cân bằng.
    """
    diag = diagnose_single_config(result, current_request, rank=1)
    proposals = _build_three_proposals(result, diag, current_request)
    balanced = proposals[1] if len(proposals) > 1 else proposals[0]
    m = diag["metrics"]

    return {
        "metrics_snapshot": {
            "config_name": diag["config_name"],
            "roi_pct": m["roi_pct"],
            "mdd_pct": m["mdd_pct"],
            "profit_factor": m["profit_factor"],
            "winrate_pct": m["winrate_pct"],
            "trades_count": m["trades_count"],
            "avg_mfe_giveback_pct": m["avg_giveback"],
            "rapid_reentry_losses": m["rapid_reentries"],
            "worst_p2_roi_pct": m["worst_p2_roi"],
        },
        "strengths": diag["strengths"],
        "weaknesses": diag["weaknesses"],
        "findings": diag["weaknesses"],
        "changes": balanced["changes"],
        "refined_payload": balanced["refined_payload"],
        "proposals": proposals,
    }
