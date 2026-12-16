from pathlib import Path
from typing import Any, Dict, List

import openpyxl
from openpyxl.styles import Font, PatternFill


def export_vn_backtest_excel(
    out_path: Path,
    symbol: str,
    timeframe: str,
    results: List[Dict[str, Any]],
    top_n: int = 10,
) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()

    hdr_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    hdr_font = Font(color="FFFFFF", bold=True)

    # Sheet 1: Top Cấu hình
    ws1 = wb.active
    ws1.title = "1_Top_Cau_Hinh"
    cols1 = ["Hạng", "Cấu hình", "ROI (%)", "Buy & Hold (%)", "MDD (%)", "Số lệnh", "Winrate (%)", "PF", "OOS 30% (%)", "Bị chặn T+2", "Vốn cuối (VNĐ)"]
    ws1.append(cols1)
    for cell in ws1[1]:
        cell.fill = hdr_fill
        cell.font = hdr_font

    for idx, r in enumerate(results[:top_n], start=1):
        ws1.append([
            idx,
            r.get("config_name", ""),
            r.get("roi_pct", 0),
            r.get("bnh_roi_pct", 0),
            r.get("mdd_pct", 0),
            r.get("total_trades", 0),
            r.get("winrate", 0),
            r.get("profit_factor", 0),
            r.get("oos_roi_pct"),
            r.get("tplus_blocked_count", 0),
            r.get("final_equity", 0),
        ])

    # Sheet 2: Chi tiết Lệnh Top 1
    ws2 = wb.create_sheet("2_Lich_Su_Lenh_Top1")
    cols2 = ["Ngày Mua", "Giá Mua (đ)", "Ngày Bán", "Giá Bán (đ)", "Số CP", "Giữ (ngày)", "Lãi/Lỗ (đ)", "Lãi/Lỗ (%)", "MAE (%)", "MFE (%)", "Lý do thoát"]
    ws2.append(cols2)
    for cell in ws2[1]:
        cell.fill = hdr_fill
        cell.font = hdr_font

    top1 = results[0] if results else {}
    for t in (top1.get("trades") or []):
        ws2.append([
            t.get("entry_time", ""),
            t.get("entry_price", 0),
            t.get("exit_time", ""),
            t.get("exit_price", 0),
            t.get("shares", 0),
            t.get("holding_days", 0),
            t.get("pnl_vnd", 0),
            t.get("pnl_pct", 0),
            t.get("mae_pct", 0),
            t.get("mfe_pct", 0),
            t.get("exit_reason", ""),
        ])

    # Sheet 3: Sóng VNINDEX
    ws3 = wb.create_sheet("3_Hieu_Suat_Theo_Song")
    cols3 = ["Giai đoạn Thị trường", "Từ ngày", "Đến ngày", "Số phiên", "ROI Chiến lược (%)", "ROI Buy & Hold (%)", "MDD (%)"]
    ws3.append(cols3)
    for cell in ws3[1]:
        cell.fill = hdr_fill
        cell.font = hdr_font

    for reg in (top1.get("regimes") or []):
        ws3.append([
            reg.get("name", ""),
            reg.get("start_date", ""),
            reg.get("end_date", ""),
            reg.get("bars", 0),
            reg.get("strategy_roi_pct", 0),
            reg.get("bnh_roi_pct", 0),
            reg.get("mdd_pct", 0),
        ])

    wb.save(out_path)
    return out_path
