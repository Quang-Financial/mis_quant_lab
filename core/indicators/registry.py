from typing import Callable, Dict, List

import numpy as np
import pandas as pd

INDICATOR_REGISTRY: Dict[str, Dict] = {}


def register_indicator(
    key: str,
    name: str,
    group: str,
    meaning: str,
    setup_guide: str,
    default_params: Dict,
):
    def decorator(func: Callable[[pd.DataFrame, Dict], pd.Series]):
        INDICATOR_REGISTRY[key] = {
            "key": key,
            "name": name,
            "group": group,
            "meaning": meaning,
            "setup_guide": setup_guide,
            "default_params": default_params,
            "fn": func,
        }
        return func

    return decorator


@register_indicator(
    key="EMA",
    name="EMA (Exponential Moving Average)",
    group="Xu hướng",
    meaning="Đường trung bình động hàm mũ, phản ứng nhanh với giá gần nhất giúp xác định xu hướng chính.",
    setup_guide="Swing 4H/1D thường dùng cặp EMA 20 / 50; lọc xu hướng dài hạn dùng EMA 200.",
    default_params={"period": 20},
)
def calc_ema(df: pd.DataFrame, params: Dict) -> pd.Series:
    period = int(params.get("period", 20))
    return df["close"].ewm(span=period, adjust=False).mean()


@register_indicator(
    key="RSI",
    name="RSI (Relative Strength Index)",
    group="Động lượng",
    meaning="Đo sức mạnh xung lực giá (0–100) để nhận diện vùng quá mua (>70) hoặc vùng hồi giá đẹp (<35–45).",
    setup_guide="Chu kỳ chuẩn: 14. Ngưỡng mua khung 4H: 25–35; khung Tuần (1W): 35–45.",
    default_params={"period": 14},
)
def calc_rsi(df: pd.DataFrame, params: Dict) -> pd.Series:
    period = int(params.get("period", 14))
    delta = df["close"].diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    # Wilder's smoothing (chuẩn TradingView)
    avg_gain = gain.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    return rsi.fillna(50.0)


@register_indicator(
    key="VOL_RATIO",
    name="Volume Ratio (Vol / MA20)",
    group="Dòng tiền",
    meaning="So sánh khối lượng hiện tại với trung bình 20 nến để xác nhận dòng tiền thật tham gia.",
    setup_guide="Hệ số > 1.2x – 1.5x giúp lọc các điểm phá vỡ giả.",
    default_params={"period": 20},
)
def calc_vol_ratio(df: pd.DataFrame, params: Dict) -> pd.Series:
    period = int(params.get("period", 20))
    ma_vol = df["volume"].rolling(window=period, min_periods=1).mean()
    return (df["volume"] / ma_vol.replace(0.0, np.nan)).fillna(1.0)


@register_indicator(
    key="ATR",
    name="ATR (Average True Range)",
    group="Biến động",
    meaning="Đo biên độ dao động trung bình của nến, dùng làm Trailing Stop động theo sóng.",
    setup_guide="Chu kỳ 14. Hệ số nhân 1.5x–2.5x cho 4H, 2.5x–3.0x cho 1D/1W.",
    default_params={"period": 14},
)
def calc_atr(df: pd.DataFrame, params: Dict) -> pd.Series:
    period = int(params.get("period", 14))
    prev_close = df["close"].shift(1)
    tr = pd.concat(
        [
            df["high"] - df["low"],
            (df["high"] - prev_close).abs(),
            (df["low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    return tr.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean().bfill()


@register_indicator(
    key="MACD_HIST",
    name="MACD Histogram (12, 26, 9)",
    group="Xu hướng & Động lượng",
    meaning="Đo độ phân kỳ giữa đường MACD và Signal; chuyển từ âm sang dương báo hiệu đảo chiều tăng.",
    setup_guide="Tham số chuẩn quốc tế (12, 26, 9).",
    default_params={"fast": 12, "slow": 26, "signal": 9},
)
def calc_macd_hist(df: pd.DataFrame, params: Dict) -> pd.Series:
    fast = int(params.get("fast", 12))
    slow = int(params.get("slow", 26))
    sig = int(params.get("signal", 9))
    ema_f = df["close"].ewm(span=fast, adjust=False).mean()
    ema_s = df["close"].ewm(span=slow, adjust=False).mean()
    macd = ema_f - ema_s
    signal = macd.ewm(span=sig, adjust=False).mean()
    return macd - signal


@register_indicator(
    key="MFI",
    name="MFI (Money Flow Index)",
    group="Dòng tiền",
    meaning="RSI có trọng số khối lượng — đo dòng tiền thực sự đang bơm vào hay rút ra.",
    setup_guide="Chu kỳ 14. Quá bán < 25–30, Quá mua > 75–80.",
    default_params={"period": 14},
)
def calc_mfi(df: pd.DataFrame, params: Dict) -> pd.Series:
    period = int(params.get("period", 14))
    tp = (df["high"] + df["low"] + df["close"]) / 3.0
    rmf = tp * df["volume"]
    diff_tp = tp.diff()
    pos_mf = np.where(diff_tp > 0, rmf, 0.0)
    neg_mf = np.where(diff_tp < 0, rmf, 0.0)
    pos_sum = pd.Series(pos_mf, index=df.index).rolling(period, min_periods=1).sum()
    neg_sum = pd.Series(neg_mf, index=df.index).rolling(period, min_periods=1).sum()
    mfr = pos_sum / neg_sum.replace(0.0, np.nan)
    mfi = 100.0 - (100.0 / (1.0 + mfr))
    return mfi.fillna(50.0)


@register_indicator(
    key="BB_PCT",
    name="Bollinger Bands %B (20, 2)",
    group="Biến động",
    meaning="Vị trí tương đối của giá trong dải Bollinger (0 = đáy band dưới, 1 = đỉnh band trên).",
    setup_guide="Chu kỳ 20, độ lệch chuẩn 2.0.",
    default_params={"period": 20, "std": 2.0},
)
def calc_bb_pct(df: pd.DataFrame, params: Dict) -> pd.Series:
    period = int(params.get("period", 20))
    std_mult = float(params.get("std", 2.0))
    sma = df["close"].rolling(period, min_periods=1).mean()
    std = df["close"].rolling(period, min_periods=1).std().fillna(0.0)
    upper = sma + std_mult * std
    lower = sma - std_mult * std
    width = (upper - lower).replace(0.0, np.nan)
    return ((df["close"] - lower) / width).fillna(0.5)


@register_indicator(
    key="RSI_BULL_DIV",
    name="RSI(14) Phân kỳ Dương (Bullish Divergence)",
    group="Động lượng & Đảo chiều",
    meaning="Giá tạo đáy sau thấp hơn đáy trước nhưng RSI(14) tạo đáy sau cao hơn (lực bán suy yếu, báo hiệu đảo chiều tăng).",
    setup_guide="Cửa sổ quét 12–20 nến, không nhìn trộm tương lai.",
    default_params={"period": 14, "lookback": 16},
)
def calc_rsi_bull_div(df: pd.DataFrame, params: Dict) -> pd.Series:
    period = int(params.get("period", 14))
    lookback = max(6, int(params.get("lookback", 16)))
    rsi = calc_rsi(df, {"period": period})
    close = df["close"].astype(float)
    # Chỉ nhìn về quá khứ [i - lookback, i - 3] (zero look-ahead)
    prior_low_price = close.shift(3).rolling(window=lookback, min_periods=4).min()
    prior_low_rsi = rsi.shift(3).rolling(window=lookback, min_periods=4).min()
    sig = (close <= prior_low_price * 1.002) & (rsi > prior_low_rsi + 2.0) & (rsi < 50.0)
    return sig.fillna(False).astype(float)


@register_indicator(
    key="RSI_BEAR_DIV",
    name="RSI(14) Phân kỳ Âm (Bearish Divergence)",
    group="Động lượng & Đảo chiều",
    meaning="Giá tạo đỉnh sau cao hơn đỉnh trước nhưng RSI(14) tạo đỉnh sau thấp hơn (lực mua suy yếu, báo hiệu đảo chiều giảm).",
    setup_guide="Cửa sổ quét 12–20 nến, dùng để chốt lời hoặc thoát lệnh.",
    default_params={"period": 14, "lookback": 16},
)
def calc_rsi_bear_div(df: pd.DataFrame, params: Dict) -> pd.Series:
    period = int(params.get("period", 14))
    lookback = max(6, int(params.get("lookback", 16)))
    rsi = calc_rsi(df, {"period": period})
    close = df["close"].astype(float)
    prior_high_price = close.shift(3).rolling(window=lookback, min_periods=4).max()
    prior_high_rsi = rsi.shift(3).rolling(window=lookback, min_periods=4).max()
    sig = (close >= prior_high_price * 0.998) & (rsi < prior_high_rsi - 2.0) & (rsi > 50.0)
    return sig.fillna(False).astype(float)


def list_indicator_metadata() -> List[Dict]:
    return [
        {
            "key": v["key"],
            "name": v["name"],
            "group": v["group"],
            "meaning": v["meaning"],
            "setup_guide": v["setup_guide"],
            "default_params": v["default_params"],
        }
        for v in INDICATOR_REGISTRY.values()
    ]


def compute_indicator(df: pd.DataFrame, key: str, params: Dict) -> pd.Series:
    if key not in INDICATOR_REGISTRY:
        raise ValueError(f"Chỉ báo '{key}' chưa được đăng ký trong hệ thống.")
    return INDICATOR_REGISTRY[key]["fn"](df, params or {})
