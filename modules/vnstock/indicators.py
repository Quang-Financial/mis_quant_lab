from typing import Dict, List

import numpy as np
import pandas as pd

from core.indicators.registry import INDICATOR_REGISTRY, compute_indicator as core_compute_indicator


VNSTOCK_EXTRA_INDICATORS: List[Dict] = [
    {
        "key": "SEPA_STAGE2",
        "name": "Minervini SEPA (Giai đoạn 2 Tăng trưởng)",
        "group": "Sách: Minervini & Weinstein",
        "meaning": "Xác nhận cổ phiếu nằm trong xu hướng tăng chuẩn: Giá > EMA(50) > EMA(150) > EMA(200) và EMA(200) dốc lên.",
        "setup_guide": "Dùng làm bộ lọc nền tảng để chỉ đánh cổ phiếu đang ở Giai đoạn 2 tăng giá, né hoàn toàn cổ phiếu rơi dài hạn.",
        "default_params": {"fast": 50, "mid": 150, "slow": 200},
    },
    {
        "key": "PCT_FROM_52W_HIGH",
        "name": "Khoảng cách Đỉnh 52 Tuần (%)",
        "group": "Sách: O'Neil CANSLIM & Minervini",
        "meaning": "Đo % giá hiện tại so với đỉnh cao nhất 250 phiên gần nhất (ví dụ -5% là sát đỉnh, -45% là rơi sâu).",
        "setup_guide": "Theo O'Neil & Minervini, siêu cổ phiếu thường nằm trong vùng >= -25% so với đỉnh 52 tuần.",
        "default_params": {"lookback": 250},
    },
    {
        "key": "RS_VNINDEX",
        "name": "Sức mạnh Tương đối vs VNINDEX (%)",
        "group": "Sách: O'Neil CANSLIM",
        "meaning": "Chênh lệch hiệu suất của cổ phiếu trừ đi hiệu suất VNINDEX trong N phiên gần nhất.",
        "setup_guide": "RS > +3% đến +5% cho thấy cổ phiếu khỏe hơn thị trường chung (Leader dẫn sóng).",
        "default_params": {"period": 20},
    },
    {
        "key": "BB_WIDTH",
        "name": "Độ nén nền giá VCP (BB Width %)",
        "group": "Sách: Minervini VCP & Bollinger",
        "meaning": "Đo độ hẹp của dải Bollinger Bands (%). Giá trị càng nhỏ chứng tỏ nền giá đang siết biên độ chặt trước khi nổ.",
        "setup_guide": "Nên kết hợp BB Width < 12%–18% kèm Volume tăng > 1.5x MA20 để bắt điểm nổ từ nền.",
        "default_params": {"period": 20, "std": 2.0},
    },
    {
        "key": "CMF",
        "name": "Chaikin Money Flow (Dòng tiền Tổ chức)",
        "group": "Sách: Marc Chaikin & Gil Morales",
        "meaning": "Đo dòng tiền vào/ra (-1 đến +1) dựa trên vị trí giá đóng cửa trong biên độ nến và khối lượng.",
        "setup_guide": "Rất nhạy với lực gom cuối phiên ATC ở CKVN. CMF(20) > 0.05 báo hiệu tiền tổ chức đang vào.",
        "default_params": {"period": 20},
    },
    {
        "key": "ADX",
        "name": "ADX (Độ mạnh Xu hướng)",
        "group": "Sách: Welles Wilder",
        "meaning": "Đo cường độ xu hướng (0–100) không phân biệt tăng/giảm, tránh vào lệnh khi cổ phiếu đi ngang ru ngủ.",
        "setup_guide": "ADX(14) > 20 xác nhận cổ phiếu đang có sóng xu hướng rõ ràng.",
        "default_params": {"period": 14},
    },
    {
        "key": "DISC_EMA200",
        "name": "Biên An Toàn Graham (% vs EMA200)",
        "group": "Sách: Benjamin Graham & Warren Buffett",
        "meaning": "Đo mức chiết khấu (%) của giá hiện tại so với đường giá trị trung bình dài hạn EMA(200).",
        "setup_guide": "Dành cho tích lũy giá trị khi Mr. Market hoảng loạn: mua cổ phiếu tốt khi chiết khấu sâu <= -15% đến -25%.",
        "default_params": {"period": 200},
    },
]


def list_vnstock_indicator_metadata() -> List[Dict]:
    base = [
        {
            "key": k,
            "name": v["name"],
            "group": v["group"],
            "meaning": v["meaning"],
            "setup_guide": v["setup_guide"],
            "default_params": v["default_params"],
        }
        for k, v in INDICATOR_REGISTRY.items()
    ]
    return base + VNSTOCK_EXTRA_INDICATORS


def compute_vnstock_indicator(
    df: pd.DataFrame,
    key: str,
    params: Dict | None = None,
    vnindex_df: pd.DataFrame | None = None,
) -> pd.Series:
    p = params or {}
    if key in INDICATOR_REGISTRY:
        return core_compute_indicator(df, key, p)

    close = df["close"].astype(float)
    high = df["high"].astype(float)
    low = df["low"].astype(float)
    vol = df["volume"].astype(float)

    if key == "SEPA_STAGE2":
        f_p = int(p.get("fast", 50))
        m_p = int(p.get("mid", 150))
        s_p = int(p.get("slow", 200))
        ema_f = close.ewm(span=f_p, adjust=False).mean()
        ema_m = close.ewm(span=m_p, adjust=False).mean()
        ema_s = close.ewm(span=s_p, adjust=False).mean()
        slope_up = ema_s > ema_s.shift(20).fillna(ema_s)
        cond = (close > ema_f) & (ema_f > ema_m) & (ema_m > ema_s) & slope_up
        return cond.astype(float)

    if key == "PCT_FROM_52W_HIGH":
        lb = int(p.get("lookback", 250))
        roll_hi = high.rolling(window=lb, min_periods=1).max()
        pct = (close / roll_hi.replace(0.0, np.nan) - 1.0) * 100.0
        return pct.fillna(0.0)

    if key == "RS_VNINDEX":
        period = int(p.get("period", 20))
        stk_ret = (close / close.shift(period).replace(0.0, np.nan) - 1.0) * 100.0
        if vnindex_df is None or vnindex_df.empty:
            return stk_ret.fillna(0.0)
        vni_map = (
            vnindex_df.assign(_d=vnindex_df["datetime_vn"].astype(str).str[:10])
            .drop_duplicates("_d")
            .set_index("_d")["close"]
            .astype(float)
        )
        stk_dates = df["datetime_vn"].astype(str).str[:10]
        vni_aligned = stk_dates.map(vni_map).ffill().bfill()
        vni_ret = (vni_aligned / vni_aligned.shift(period).replace(0.0, np.nan) - 1.0) * 100.0
        return (stk_ret - vni_ret).fillna(0.0)

    if key == "BB_WIDTH":
        period = int(p.get("period", 20))
        std_mult = float(p.get("std", 2.0))
        ma = close.rolling(window=period, min_periods=1).mean()
        sd = close.rolling(window=period, min_periods=1).std().fillna(0.0)
        width_pct = (2.0 * std_mult * sd / ma.replace(0.0, np.nan)) * 100.0
        return width_pct.fillna(0.0)

    if key == "CMF":
        period = int(p.get("period", 20))
        hl_range = (high - low).replace(0.0, np.nan)
        mfm = ((close - low) - (high - close)) / hl_range
        mfm = mfm.fillna(0.0)
        mfv = mfm * vol
        denom = vol.rolling(window=period, min_periods=1).sum().replace(0.0, np.nan)
        cmf = mfv.rolling(window=period, min_periods=1).sum() / denom
        return cmf.fillna(0.0)

    if key == "ADX":
        period = int(p.get("period", 14))
        up_move = high.diff()
        down_move = -low.diff()
        plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
        minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
        prev_close = close.shift(1)
        tr = pd.concat(
            [high - low, (high - prev_close).abs(), (low - prev_close).abs()],
            axis=1,
        ).max(axis=1)
        atr = tr.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean().replace(0.0, np.nan)
        plus_di = 100.0 * pd.Series(plus_dm, index=df.index).ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean() / atr
        minus_di = 100.0 * pd.Series(minus_dm, index=df.index).ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean() / atr
        dx = 100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0.0, np.nan)
        adx = dx.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
        return adx.fillna(15.0)

    if key == "DISC_EMA200":
        period = int(p.get("period", 200))
        ema_l = close.ewm(span=period, adjust=False).mean()
        return ((close / ema_l.replace(0.0, np.nan) - 1.0) * 100.0).fillna(0.0)

    if key == "AVG_VALUE_20D":
        # Tỷ VNĐ / phiên (chú ý close đã chuẩn hóa về VNĐ)
        val_bn = (close * vol) / 1_000_000_000.0
        return val_bn.rolling(window=20, min_periods=1).mean().fillna(0.0)

    raise ValueError(f"Chỉ báo CKVN '{key}' không hỗ trợ.")
