from pathlib import Path
from typing import Any, Dict, List

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


def export_backtest_to_excel(
    results: List[Dict[str, Any]],
    output_path: Path,
    exchange: str = "Binance",
    symbol: str = "BTC/USDT",
    top_n: int = 10,
) -> Path:
    """
    Xuất file Excel (.xlsx) 3 Sheet chuẩn hóa:
    1. Tong_Hop_Cau_Hinh (Tham số test + Kết quả test)
    2. Chi_Tiet_Lenh_Mua_Ban (Toàn bộ lệnh vào/ra & lý do)
    3. Nguyen_Ly_Va_Diem_Toi_Uu (Nguyên lý vào/ra + Điểm tối ưu + Từ điển ROI/MDD)
    """
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    selected = results[:top_n]

    wb = Workbook()
    header_fill = PatternFill(start_color="0F766E", end_color="0F766E", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF")

    def style_sheet(ws, headers: List[str]):
        ws.append(headers)
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    def auto_width(ws):
        for col in ws.columns:
            max_len = 0
            col_letter = get_column_letter(col[0].column)
            for cell in col:
                val = str(cell.value or "")
                max_len = max(max_len, len(val))
            ws.column_dimensions[col_letter].width = min(52, max(12, max_len + 4))

    # Sheet 1: Tổng hợp cấu hình
    ws1 = wb.active
    ws1.title = "1_Tong_Hop_Cau_Hinh"
    style_sheet(
        ws1,
        [
            "Hạng",
            "Tên Cấu Hình",
            "Sàn & Mã",
            "Khung",
            "Điểm",
            "ROI (%)",
            "MDD (% Tổng Vốn)",
            "Buy & Hold ROI (%)",
            "Buy & Hold MDD (%)",
            "Số Lệnh",
            "Thắng / Thua",
            "Winrate (%)",
            "Profit Factor",
            "Tham Số Chi Tiết",
        ],
    )
    for idx, r in enumerate(selected, start=1):
        ws1.append(
            [
                idx,
                r["config_name"],
                f"{exchange.upper()} - {symbol}",
                r["timeframe"],
                r["score"],
                r["roi_pct"],
                r["mdd_pct"],
                r["buy_hold_roi_pct"],
                r["buy_hold_mdd_pct"],
                r["total_trades"],
                f"{r['win_count']} / {r['loss_count']}",
                r["winrate_pct"],
                r["profit_factor"],
                str(r.get("params", "")),
            ]
        )
    auto_width(ws1)

    # Sheet 2: Chi tiết lệnh mua bán
    ws2 = wb.create_sheet(title="2_Chi_Tiet_Lenh_Mua_Ban")
    style_sheet(
        ws2,
        [
            "Tên Cấu Hình",
            "Mã Lệnh",
            "Thời Gian Mua",
            "Giá Mua",
            "Thời Gian Bán",
            "Giá Bán",
            "Lãi / Lỗ (USDT)",
            "Lãi / Lỗ (%)",
            "Lý Do Vào Lệnh",
            "Lý Do Thoát Lệnh",
        ],
    )
    for r in selected:
        for t_idx, t in enumerate(r.get("trades", []), start=1):
            ws2.append(
                [
                    r["config_name"],
                    f"#{t_idx}",
                    t["entry_time"],
                    t["entry_price"],
                    t["exit_time"],
                    t["exit_price"],
                    t["pnl_usd"],
                    t["pnl_pct"],
                    t["entry_reason"],
                    t["exit_reason"],
                ]
            )
    auto_width(ws2)

    # Sheet 3: Nguyên lý & Điểm tối ưu + Từ điển
    ws3 = wb.create_sheet(title="3_Nguyen_Ly_Va_Diem_Toi_Uu")
    style_sheet(
        ws3,
        [
            "Tên Cấu Hình",
            "Nguyên Lý Vào Lệnh (Entry)",
            "Nguyên Lý Thoát Lệnh (Exit / SL / TP)",
            "Điểm Tối Ưu & Đánh Giá",
            "Ghi Chú Chỉ Số (ROI, MDD, PF)",
        ],
    )
    for r in selected:
        notes_joined = " | ".join(r.get("eval_notes", [])) or "Đạt chuẩn bộ lọc định lượng."
        ws3.append(
            [
                r["config_name"],
                r.get("entry_logic", r["config_name"]),
                r.get("exit_logic", "Trailing Stop ATR / Stop Loss"),
                notes_joined,
                "ROI: Tỷ suất sinh lời ròng (%) | MDD: Mức sụt giảm vốn tối đa từ đỉnh xuống đáy (%) | PF: Tổng lãi / Tổng lỗ (>1.5 là tốt).",
            ]
        )
    auto_width(ws3)

    wb.save(output_path)
    return output_path
