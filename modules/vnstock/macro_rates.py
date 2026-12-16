import json
import re
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

import requests

VN_TZ = timezone(timedelta(hours=7))

# Chuỗi lịch sử vĩ mô lãi suất Việt Nam (2020 - T12/2026) làm nền tham chiếu trước khi có snapshot live hàng ngày
HISTORICAL_MACRO_SERIES: List[Dict[str, Any]] = [
    {"date": "2020-01-15", "policy_rate": 6.00, "interbank_on": 2.80, "deposit_12m": 6.80, "credit_growth": 13.6, "note": "Trước Covid-19"},
    {"date": "2020-05-15", "policy_rate": 4.50, "interbank_on": 1.10, "deposit_12m": 6.10, "credit_growth": 2.0, "note": "NHNN hạ LS lần 2 hỗ trợ Covid"},
    {"date": "2020-10-15", "policy_rate": 4.00, "interbank_on": 0.25, "deposit_12m": 5.60, "credit_growth": 6.1, "note": "Pha Tiền Rẻ (4.0%)"},
    {"date": "2021-06-15", "policy_rate": 4.00, "interbank_on": 0.90, "deposit_12m": 5.50, "credit_growth": 5.5, "note": "Bơm tín dụng, sóng Uptrend 2021"},
    {"date": "2021-12-15", "policy_rate": 4.00, "interbank_on": 1.20, "deposit_12m": 5.55, "credit_growth": 13.6, "note": "Cuối chu kỳ tiền rẻ"},
    {"date": "2022-06-15", "policy_rate": 4.00, "interbank_on": 1.80, "deposit_12m": 5.80, "credit_growth": 8.5, "note": "Fed bắt đầu tăng mạnh LS"},
    {"date": "2022-09-23", "policy_rate": 5.00, "interbank_on": 5.20, "deposit_12m": 6.90, "credit_growth": 10.5, "note": "NHNN tăng LS điều hành +1%"},
    {"date": "2022-10-25", "policy_rate": 6.00, "interbank_on": 6.40, "deposit_12m": 8.60, "credit_growth": 11.5, "note": "Đỉnh thắt chặt 6.0% (Pha 3B-4)"},
    {"date": "2023-03-15", "policy_rate": 6.00, "interbank_on": 4.90, "deposit_12m": 8.20, "credit_growth": 1.6, "note": "Bắt đầu đảo chiều chính sách"},
    {"date": "2023-06-19", "policy_rate": 4.50, "interbank_on": 0.85, "deposit_12m": 6.80, "credit_growth": 3.5, "note": "4 lần giảm LS liên tiếp về 4.5%"},
    {"date": "2023-12-15", "policy_rate": 4.50, "interbank_on": 0.65, "deposit_12m": 5.10, "credit_growth": 13.7, "note": "Mặt bằng huy động tạo đáy"},
    {"date": "2024-06-15", "policy_rate": 4.50, "interbank_on": 4.20, "deposit_12m": 4.95, "credit_growth": 4.4, "note": "Áp lực tỷ giá, LNH nhích tăng"},
    {"date": "2024-12-15", "policy_rate": 4.50, "interbank_on": 4.10, "deposit_12m": 5.25, "credit_growth": 13.8, "note": "Ổn định cuối 2024"},
    {"date": "2025-06-15", "policy_rate": 4.50, "interbank_on": 3.60, "deposit_12m": 5.45, "credit_growth": 7.2, "note": "Duy trì chính sách nới lỏng có kiểm soát"},
    {"date": "2025-12-15", "policy_rate": 4.50, "interbank_on": 4.15, "deposit_12m": 5.65, "credit_growth": 14.0, "note": "Tín dụng tăng tốc cuối năm"},
    {"date": "2026-06-15", "policy_rate": 4.50, "interbank_on": 4.40, "deposit_12m": 6.20, "credit_growth": 8.5, "note": "Huy động nhích tăng theo nhu cầu vốn"},
    {"date": "2026-10-15", "policy_rate": 4.50, "interbank_on": 4.85, "deposit_12m": 6.95, "credit_growth": 12.8, "note": "Fed/ECB tăng LS, áp lực tỷ giá"},
    {"date": "2026-11-30", "policy_rate": 4.50, "interbank_on": 6.10, "deposit_12m": 6.85, "credit_growth": 14.4, "note": "Căng thanh khoản ngắn hạn cuối T11"},
    {"date": "2026-12-12", "policy_rate": 4.50, "interbank_on": 4.30, "deposit_12m": 5.80, "credit_growth": 14.4, "note": "LNH hạ nhiệt về 4.1-4.5%"},
]

DEFAULT_VN_MACRO_INPUTS: Dict[str, Any] = {
    "policy_rate": 4.5,
    "interbank_on": 4.3,
    "deposit_12m": 5.8,
    "credit_growth": 14.4,
    "pe_vnindex": 13.8,
    "sbv_tightening": False,
    "as_of": "2026-12-13",
    "source": "Nền dữ liệu NHNN & CafeF (T12/2026)",
    "auto_synced": False,
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept-Language": "vi-VN,vi;q=0.9,en;q=0.8",
}


def _to_float_vi(txt: str) -> Optional[float]:
    cleaned = re.sub(r"[^0-9.,]", "", txt or "").replace(",", ".")
    if not cleaned:
        return None
    try:
        v = float(cleaned)
        return v if 0.05 <= v <= 25.0 else None
    except ValueError:
        return None


def _strip_tags(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html or "").split())


def _fetch_cafef_deposit_12m() -> Optional[float]:
    """Tải bảng lãi suất huy động NHTM từ CafeF và tính trung bình đúng cột kỳ hạn 12T."""
    try:
        r = requests.get("https://cafef.vn/du-lieu/lai-suat-ngan-hang.chn", headers=HEADERS, timeout=10)
        if r.status_code != 200:
            return None
        rows = re.findall(r"<tr[^>]*>(.*?)</tr>", r.text, flags=re.S | re.I)
        col_12m = None
        vals_12m: List[float] = []
        for row in rows:
            ths = [_strip_tags(c).lower() for c in re.findall(r"<th[^>]*>(.*?)</th>", row, flags=re.S | re.I)]
            if ths and any("12" in h for h in ths):
                for idx, h in enumerate(ths):
                    if "12" in h:
                        col_12m = idx
                        break
                continue
            cells = [_strip_tags(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, flags=re.S | re.I)]
            target_idx = col_12m if col_12m is not None else 5
            if len(cells) > target_idx:
                v = _to_float_vi(cells[target_idx])
                if v is not None and 2.5 <= v <= 12.0:
                    vals_12m.append(v)
        if len(vals_12m) >= 5:
            return round(sum(vals_12m) / len(vals_12m), 2)
    except Exception:
        return None
    return None


def _fetch_sbv_rates() -> Dict[str, float]:
    """Tải lãi suất liên ngân hàng qua đêm & lãi suất điều hành từ cổng thông tin NHNN (sbv.gov.vn)."""
    out: Dict[str, float] = {}
    try:
        r = requests.get("https://www.sbv.gov.vn/webcenter/portal/vi/menu/trangchu/ls", headers=HEADERS, timeout=10)
        if r.status_code != 200:
            return out
        rows = re.findall(r"<tr[^>]*>(.*?)</tr>", r.text, flags=re.S | re.I)
        for row in rows:
            cells = [_strip_tags(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, flags=re.S | re.I)]
            if len(cells) >= 2:
                label = cells[0].lower()
                if "qua đêm" in label and "interbank_on" not in out:
                    for c in cells[1:]:
                        v = _to_float_vi(c)
                        if v is not None and 0.1 <= v <= 15.0:
                            out["interbank_on"] = round(v, 2)
                            break
                if ("tái cấp vốn" in label or "omo" in label or "điều hành" in label) and "policy_rate" not in out:
                    for c in cells[1:]:
                        v = _to_float_vi(c)
                        if v is not None and 2.0 <= v <= 12.0:
                            out["policy_rate"] = round(v, 2)
                            break
        if "interbank_on" not in out or "policy_rate" not in out:
            txt = _strip_tags(r.text)
            if "interbank_on" not in out:
                m_on = re.search(r"Qua\s*đêm[^0-9]{0,40}([0-9]+[.,][0-9]+)", txt, flags=re.I)
                if m_on:
                    v = _to_float_vi(m_on.group(1))
                    if v is not None:
                        out["interbank_on"] = round(v, 2)
            if "policy_rate" not in out:
                m_pol = re.search(r"(?:tái\s*cấp\s*vốn|OMO|điều\s*hành)[^0-9]{0,40}([0-9]+[.,][0-9]+)", txt, flags=re.I)
                if m_pol:
                    v = _to_float_vi(m_pol.group(1))
                    if v is not None and 2.0 <= v <= 12.0:
                        out["policy_rate"] = round(v, 2)
    except Exception:
        pass
    return out


def get_macro_history(db_mgr) -> List[Dict[str, Any]]:
    """Trả về chuỗi lịch sử lãi suất (gồm dữ liệu lịch sử 2020-2026 + các điểm đã đồng bộ live hàng ngày)."""
    by_date: Dict[str, Dict[str, Any]] = {x["date"]: dict(x) for x in HISTORICAL_MACRO_SERIES}
    raw = db_mgr.get_setting("vnstock_macro_history_json", "")
    if raw:
        try:
            saved = json.loads(raw)
            if isinstance(saved, list):
                for item in saved:
                    if isinstance(item, dict) and item.get("date"):
                        by_date[str(item["date"])] = item
        except Exception:
            pass
    return [by_date[k] for k in sorted(by_date.keys())]


def sync_live_macro_rates(db_mgr, force: bool = False) -> Dict[str, Any]:
    """Tự động đồng bộ cả 3 lãi suất hàng ngày từ NHNN (sbv.gov.vn) & CafeF; lưu điểm hàng ngày lên biểu đồ."""
    now_vn = datetime.now(VN_TZ)
    today_str = now_vn.strftime("%Y-%m-%d")

    cur = dict(DEFAULT_VN_MACRO_INPUTS)
    raw_cur = db_mgr.get_setting("vnstock_macro_inputs_json", "")
    if raw_cur:
        try:
            saved = json.loads(raw_cur)
            if isinstance(saved, dict):
                cur.update(saved)
        except Exception:
            pass

    last_sync_iso = db_mgr.get_setting("vnstock_macro_last_sync", "")
    last_sync_date = db_mgr.get_setting("vnstock_macro_last_date", "")
    if not force and last_sync_iso and last_sync_date == today_str:
        try:
            last_dt = datetime.fromisoformat(last_sync_iso)
            if (now_vn - last_dt).total_seconds() < 4 * 3600:
                return cur
        except Exception:
            pass

    dep_12m = _fetch_cafef_deposit_12m()
    sbv = _fetch_sbv_rates()

    updated_sources: List[str] = []
    if sbv.get("interbank_on") is not None:
        cur["interbank_on"] = sbv["interbank_on"]
        updated_sources.append("SBV (LNH)")
    if sbv.get("policy_rate") is not None:
        cur["policy_rate"] = sbv["policy_rate"]
        if "SBV (LNH)" not in updated_sources:
            updated_sources.append("SBV (Điều hành)")
    if dep_12m is not None:
        cur["deposit_12m"] = dep_12m
        updated_sources.append("CafeF (Huy động 12T)")

    cur["as_of"] = today_str
    cur["auto_synced"] = bool(updated_sources)
    if updated_sources:
        cur["source"] = "Tự động hàng ngày: " + " & ".join(updated_sources)
    else:
        cur["source"] = f"Nền tham chiếu mới nhất (đồng bộ {today_str})"

    db_mgr.set_setting("vnstock_macro_inputs_json", json.dumps(cur, ensure_ascii=False))
    db_mgr.set_setting("vnstock_macro_last_sync", now_vn.isoformat())
    db_mgr.set_setting("vnstock_macro_last_date", today_str)

    # Lưu điểm dữ liệu hôm nay vào chuỗi lịch sử biểu đồ (mỗi ngày 1 điểm)
    hist = get_macro_history(db_mgr)
    by_date = {x["date"]: x for x in hist}
    by_date[today_str] = {
        "date": today_str,
        "policy_rate": float(cur["policy_rate"]),
        "interbank_on": float(cur["interbank_on"]),
        "deposit_12m": float(cur["deposit_12m"]),
        "credit_growth": float(cur.get("credit_growth", 14.4)),
        "note": cur["source"],
    }
    sorted_hist = [by_date[k] for k in sorted(by_date.keys())]
    db_mgr.set_setting("vnstock_macro_history_json", json.dumps(sorted_hist[-2000:], ensure_ascii=False))
    return cur
