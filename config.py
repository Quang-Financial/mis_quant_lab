from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
PARQUET_DIR = DATA_DIR / "parquet"
DB_PATH = DATA_DIR / "mis_quant.db"

# Múi giờ chuẩn hiển thị cho trader Việt Nam
LOCAL_TZ = "Asia/Ho_Chi_Minh"

# Khung thời gian hỗ trợ chuẩn hóa
SUPPORTED_TIMEFRAMES = ["1h", "4h", "1d", "1w", "1M"]

# Danh sách sàn Crypto tin cậy mặc định
SUPPORTED_EXCHANGES = ["binance", "okx", "coinbase"]

DEFAULT_WATCHLIST = [
    {"module": "spot", "exchange": "binance", "symbol": "BTC/USDT"},
    {"module": "spot", "exchange": "binance", "symbol": "ETH/USDT"},
    {"module": "spot", "exchange": "binance", "symbol": "SOL/USDT"},
]
