from typing import Optional
import requests


class TelegramNotifier:
    """Gửi tin nhắn cảnh báo điểm Mua/Bán Crypto Spot về iPhone qua Telegram Bot API."""

    def __init__(self, bot_token: str = "", chat_id: str = ""):
        self.bot_token = bot_token.strip()
        self.chat_id = chat_id.strip()

    def is_configured(self) -> bool:
        return bool(self.bot_token and self.chat_id)

    def send_message(self, text: str) -> dict:
        if not self.is_configured():
            return {"ok": False, "error": "Chưa cấu hình Telegram Bot Token hoặc Chat ID."}
        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        try:
            resp = requests.post(
                url,
                json={"chat_id": self.chat_id, "text": text, "parse_mode": "HTML"},
                timeout=10,
            )
            data = resp.json()
            return {"ok": bool(data.get("ok")), "response": data}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
