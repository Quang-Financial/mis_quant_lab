import math
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

VN_STRATEGIC_SECTORS: List[Dict[str, Any]] = [
    {
        "id": "banking",
        "name": "Ngân hàng (Mạch máu vốn)",
        "priority_rank": 1,
        "horizon_theme": "Cấp vốn cho tăng trưởng GDP & hưởng lợi nâng hạng thị trường",
        "special_metrics": "ROE > 15%, CASA cao, Nợ xấu (NPL) < 1.5%, Bao phủ nợ xấu (LLR) > 100%, CAR",
        "valuation_method": "P/B so với ROE (không dùng Nợ/VCSH kiểu sản xuất)",
        "is_financial": True,
        "leaders": ["VCB", "ACB", "MBB", "TCB", "CTG"],
    },
    {
        "id": "tech_telecom",
        "name": "Công nghệ – Viễn thông (Động lực số)",
        "priority_rank": 2,
        "horizon_theme": "Chuyển đổi số quốc gia, AI, Data Center, 5G & xuất khẩu phần mềm toàn cầu",
        "special_metrics": "ROIC/ROE > 20%, Tăng trưởng doanh thu/LN bền vững, FCF dương, doanh thu ngoại tệ",
        "valuation_method": "P/E, PEG & Payback Time (Rule #1)",
        "is_financial": False,
        "leaders": ["FPT", "CTR", "CMG", "FOX"],
    },
    {
        "id": "industrial_park_port",
        "name": "BĐS KCN & Cảng biển (Đón FDI & Xuất khẩu)",
        "priority_rank": 3,
        "horizon_theme": "Hưởng lợi trực tiếp chuỗi cung ứng China+1, FDI công nghệ cao & giao thương biển",
        "special_metrics": "Quỹ đất sạch thương phẩm, Người mua trả tiền trước, Tiền mặt ròng, Sản lượng TEU",
        "valuation_method": "RNAV, EV/EBITDA, P/B",
        "is_financial": False,
        "leaders": ["IDC", "KBC", "SZC", "GMD", "HAH"],
    },
    {
        "id": "industry_infra_energy",
        "name": "Công nghiệp Nền tảng, Vật liệu & Điện",
        "priority_rank": 4,
        "horizon_theme": "Xương sống đầu tư công (cao tốc, sân bay Long Thành, đường sắt) & Quy hoạch điện VIII",
        "special_metrics": "Thị phần số 1, Giá vốn biên thấp, Nợ vay/EBITDA giảm sau CapEx, Tự chủ công suất",
        "valuation_method": "P/B theo chu kỳ & EV/EBITDA",
        "is_financial": False,
        "leaders": ["HPG", "DGC", "REE", "PC1", "BMP"],
    },
    {
        "id": "retail_consumer",
        "name": "Bán lẻ & Tiêu dùng Thiết yếu (Trung lưu hóa)",
        "priority_rank": 5,
        "horizon_theme": "100 triệu dân & tầng lớp trung lưu tăng nhanh thúc đẩy bán lẻ hiện đại",
        "special_metrics": "Tăng trưởng/cửa hàng (SSSG), Vòng quay tồn kho, OCF/LNST > 1, ROE bền vững",
        "valuation_method": "P/E, EV/Sales & Payback Time",
        "is_financial": False,
        "leaders": ["MWG", "PNJ", "VNM", "FRT", "MSN"],
    },
    {
        "id": "securities",
        "name": "Chứng khoán (Nâng hạng & Thị trường vốn)",
        "priority_rank": 6,
        "horizon_theme": "Đón sóng nâng hạng FTSE/MSCI & mở rộng kênh huy động vốn trung-dài hạn",
        "special_metrics": "Thị phần môi giới, Dư nợ Margin/VCSH, Chất lượng danh mục tự doanh FVTPL",
        "valuation_method": "P/B theo chu kỳ thanh khoản",
        "is_financial": True,
        "leaders": ["SSI", "VCI", "HCM", "VND", "MBS"],
    },
    {
        "id": "residential_re",
        "name": "BĐS Dân cư (Đô thị hóa chọn lọc)",
        "priority_rank": 7,
        "horizon_theme": "Nhu cầu ở thực tại đô thị vệ tinh & hạ tầng vành đai (chọn lọc pháp lý sạch)",
        "special_metrics": "Quỹ đất sạch pháp lý, Người mua trả tiền trước, Nợ vay/VCSH thấp",
        "valuation_method": "P/B & RNAV (chiết khấu sâu)",
        "is_financial": False,
        "leaders": ["VHM", "NLG", "KDH"],
    },
]

SYMBOL_SECTOR_MAP: Dict[str, str] = {
    sym: sec["id"]
    for sec in VN_STRATEGIC_SECTORS
    for sym in sec["leaders"]
}


def get_sector_by_symbol(symbol: str) -> Dict[str, Any]:
    sym = symbol.strip().upper()
    sec_id = SYMBOL_SECTOR_MAP.get(sym)
    for sec in VN_STRATEGIC_SECTORS:
        if sec["id"] == sec_id:
            return sec
    return {
        "id": "other",
        "name": "Doanh nghiệp khác / Tự chọn",
        "priority_rank": 99,
        "horizon_theme": "Đánh giá theo sức khỏe tài chính, con hào kinh tế & biên an toàn Payback Time",
        "special_metrics": "ROE > 15%, Nợ/VCSH < 1, P/E & P/B hợp lý, tăng trưởng ổn định",
        "valuation_method": "Payback Time & Graham",
        "is_financial": False,
        "leaders": [],
    }


class VnFundamentalScreener:
    def __init__(self, db_path: Path):
        import threading, json as _json
        self.db_path = Path(db_path)
        self._tls = threading.local()
        self._breaker_lock = threading.Lock()
        self._ssi_fail_count = 0
        self._ssi_breaker_until = 0.0
        self._seed_data: Dict[str, Any] = {}
        seed_path = Path(__file__).resolve().parent / "vn_fundamental_seed.json"
        if seed_path.exists():
            try:
                self._seed_data = _json.loads(seed_path.read_text(encoding="utf-8"))
            except Exception:
                self._seed_data = {}
        self._init_table()

    def _get_session(self) -> requests.Session:
        sess = getattr(self._tls, "session", None)
        if sess is None:
            from requests.adapters import HTTPAdapter
            sess = requests.Session()
            sess.mount("https://", HTTPAdapter(pool_connections=8, pool_maxsize=8))
            self._tls.session = sess
        return sess

    def _conn(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_table(self) -> None:
        with self._conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS vn_company_reviews (
                    symbol TEXT PRIMARY KEY,
                    sector_id TEXT,
                    moat_type TEXT,
                    management_score INTEGER DEFAULT 3,
                    catalysts_1_3y TEXT,
                    risks_thesis_breaker TEXT,
                    custom_note TEXT,
                    updated_at TEXT
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS vn_fundamental_cache (
                    symbol TEXT PRIMARY KEY,
                    history_json TEXT,
                    updated_at TEXT
                )
                """
            )

    def get_review(self, symbol: str) -> Dict[str, Any]:
        sym = symbol.strip().upper()
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM vn_company_reviews WHERE symbol=?", (sym,)).fetchone()
            if row:
                return dict(row)
        sec = get_sector_by_symbol(sym)
        return {
            "symbol": sym,
            "sector_id": sec["id"],
            "moat_type": "",
            "management_score": 3,
            "catalysts_1_3y": "",
            "risks_thesis_breaker": "",
            "custom_note": "",
            "updated_at": "",
        }

    def list_reviews(self) -> Dict[str, Dict[str, Any]]:
        with self._conn() as conn:
            rows = conn.execute("SELECT * FROM vn_company_reviews").fetchall()
            return {r["symbol"]: dict(r) for r in rows}

    def save_review(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        sym = str(payload.get("symbol") or "").strip().upper()
        if not sym:
            raise ValueError("Thiếu mã cổ phiếu")
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        sec_id = str(payload.get("sector_id") or get_sector_by_symbol(sym)["id"])
        moat_type = str(payload.get("moat_type") or "")
        mgmt = max(1, min(5, int(payload.get("management_score") or 3)))
        cat = str(payload.get("catalysts_1_3y") or "")
        risk = str(payload.get("risks_thesis_breaker") or "")
        note = str(payload.get("custom_note") or "")
        with self._conn() as conn:
            conn.execute(
                """
                INSERT INTO vn_company_reviews(symbol, sector_id, moat_type, management_score, catalysts_1_3y, risks_thesis_breaker, custom_note, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(symbol) DO UPDATE SET
                    sector_id=excluded.sector_id,
                    moat_type=excluded.moat_type,
                    management_score=excluded.management_score,
                    catalysts_1_3y=excluded.catalysts_1_3y,
                    risks_thesis_breaker=excluded.risks_thesis_breaker,
                    custom_note=excluded.custom_note,
                    updated_at=excluded.updated_at
                """,
                (sym, sec_id, moat_type, mgmt, cat, risk, note, now),
            )
        return self.get_review(sym)

    @staticmethod
    def _headers(user_agent: Optional[str] = None) -> Dict[str, str]:
        return {
            "User-Agent": user_agent or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Referer": "https://iboard.ssi.com.vn/",
            "Origin": "https://iboard.ssi.com.vn",
            "Accept": "application/json, text/plain, */*",
        }

    def _ssi_get(self, url: str, params: Optional[Dict[str, Any]] = None, timeout: int = 8):
        import time as _time
        with self._breaker_lock:
            if _time.monotonic() < self._ssi_breaker_until:
                return None
        uas = [
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Mozilla/5.0 (compatible; Google-Agent; +https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)",
        ]
        last_resp = None
        for ua in uas:
            try:
                r = self._get_session().get(url, params=params, headers=self._headers(ua), timeout=(2.5, 4.0))
                last_resp = r
                if r is not None and r.status_code == 200:
                    with self._breaker_lock:
                        self._ssi_fail_count = 0
                    return r
            except Exception:
                continue
        with self._breaker_lock:
            self._ssi_fail_count += 1
            if self._ssi_fail_count >= 2:
                self._ssi_breaker_until = _time.monotonic() + 180.0
        return last_resp

    def fetch_ssi_history(self, symbol: str, limit: int = 16, force: bool = False, cache_first: bool = True) -> List[Dict[str, Any]]:
        import json as _json
        sym = symbol.strip().upper()
        if not force:
            try:
                with self._conn() as conn:
                    row = conn.execute("SELECT history_json, updated_at FROM vn_fundamental_cache WHERE symbol=?", (sym,)).fetchone()
                    if row and row["history_json"] and row["updated_at"]:
                        dt_upd = datetime.strptime(row["updated_at"], "%Y-%m-%d %H:%M:%S")
                        if (datetime.now() - dt_upd).total_seconds() < 7 * 86400:
                            cached = _json.loads(row["history_json"])
                            if cached:
                                return cached[:limit]
            except Exception:
                pass
            if cache_first:
                seed_entry = self._seed_data.get(sym) or {}
                if seed_entry.get("history"):
                    return seed_entry["history"][:limit]
        out: List[Dict[str, Any]] = []

        # 1. Try SSI iBoard finance-indicator (pageSize must be 10, 20, 50, 100 or 1000)
        page_size = 10 if limit <= 10 else (20 if limit <= 20 else 50)
        url = f"https://iboard-api.ssi.com.vn/statistics/company/ssmi/finance-indicator?symbol={sym}&page=1&pageSize={page_size}"
        try:
            r = self._ssi_get(url, timeout=8)
            if r is not None and r.status_code == 200:
                payload = r.json()
                items = payload.get("data") if isinstance(payload, dict) else payload
                if isinstance(items, list):
                    for d in items[:limit]:
                        roe_raw = d.get("roe")
                        roe_pct = None
                        if roe_raw is not None:
                            rv = float(roe_raw)
                            roe_pct = round(rv * 100.0 if abs(rv) <= 1.5 else rv, 2)
                        de_raw = next((d.get(k) for k in ("debtEquity", "debtOnEquity", "debtToEquity") if d.get(k) is not None), None)
                        pe_raw = d.get("pe")
                        pb_raw = d.get("pb")
                        eps_raw = d.get("eps")
                        bvps_raw = next((d.get(k) for k in ("bv", "bvps") if d.get(k) is not None), None)
                        yr = d.get("year") or d.get("yearReport") or ""
                        qt = d.get("quarter") or d.get("lengthReport")
                        period_lbl = f"Q{qt}/{yr}" if qt else str(yr or "--")
                        out.append({
                            "period": period_lbl,
                            "pe": round(float(pe_raw), 2) if pe_raw is not None else None,
                            "pb": round(float(pb_raw), 2) if pb_raw is not None else None,
                            "roe": roe_pct,
                            "debt_to_equity": round(float(de_raw), 2) if de_raw is not None else None,
                            "eps": round(float(eps_raw), 0) if eps_raw is not None else None,
                            "bvps": round(float(bvps_raw), 0) if bvps_raw is not None else None,
                        })
        except Exception:
            pass

        # 2. Fast fallback to Simplize public API if SSI returned empty or timed out
        if not out:
            simp_url = f"https://api.simplize.vn/api/company/summary/{sym}"
            try:
                r = self._get_session().get(simp_url, headers={"User-Agent": self._headers()["User-Agent"], "Accept": "application/json"}, timeout=(2.5, 4.0))
                if r is not None and r.status_code == 200:
                    sd = (r.json() or {}).get("data") or {}
                    if sd.get("peRatio") is not None or sd.get("pbRatio") is not None:
                        roe_v = sd.get("roe")
                        out.append({
                            "period": "TTM",
                            "pe": round(float(sd["peRatio"]), 2) if sd.get("peRatio") is not None else None,
                            "pb": round(float(sd["pbRatio"]), 2) if sd.get("pbRatio") is not None else None,
                            "roe": round(float(roe_v), 2) if roe_v is not None else None,
                            "debt_to_equity": None,
                            "eps": round(float(sd["epsRatio"]), 0) if sd.get("epsRatio") is not None else None,
                            "bvps": round(float(sd["priceClose"]) / float(sd["pbRatio"]), 0) if (sd.get("priceClose") and sd.get("pbRatio")) else None,
                        })
            except Exception:
                pass

        # 3. Persist to SQLite cache or read from cache on offline/error
        if out:
            try:
                now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                with self._conn() as conn:
                    conn.execute(
                        "INSERT INTO vn_fundamental_cache(symbol, history_json, updated_at) VALUES (?, ?, ?) ON CONFLICT(symbol) DO UPDATE SET history_json=excluded.history_json, updated_at=excluded.updated_at",
                        (sym, _json.dumps(out, ensure_ascii=False), now),
                    )
            except Exception:
                pass
            return out

        try:
            with self._conn() as conn:
                row = conn.execute("SELECT history_json FROM vn_fundamental_cache WHERE symbol=?", (sym,)).fetchone()
                if row and row["history_json"]:
                    return _json.loads(row["history_json"])[:limit]
        except Exception:
            pass
        seed_entry = self._seed_data.get(sym) or {}
        if seed_entry.get("history"):
            return seed_entry["history"][:limit]
        return []

    def fetch_latest_price_ssi(self, symbol: str) -> Optional[float]:
        sym = symbol.strip().upper()
        now_sec = int(datetime.now().timestamp())
        from_sec = now_sec - 14 * 86400
        url = "https://iboard-api.ssi.com.vn/statistics/charts/history"
        try:
            r = self._ssi_get(
                url,
                params={"resolution": "1D", "symbol": sym, "from": from_sec, "to": now_sec},
                timeout=6,
            )
            if r is not None and r.status_code == 200:
                c_list = (r.json().get("data") or {}).get("c") or []
                if c_list:
                    val = float(c_list[-1])
                    if 0 < val < 1500:
                        val = round(val * 1000.0, 0)
                    return val
        except Exception:
            pass
        return None

    def analyze_symbol(self, symbol: str, current_price: Optional[float] = None, force: bool = False, cache_first: bool = True) -> Dict[str, Any]:
        sym = symbol.strip().upper()
        sec = get_sector_by_symbol(sym)
        is_fin = bool(sec.get("is_financial"))
        if current_price and 0 < current_price < 1500:
            current_price = round(float(current_price) * 1000.0, 0)
        price_source = "local_1d" if (current_price and current_price > 0) else "none"
        hist = self.fetch_ssi_history(sym, limit=16, force=force, cache_first=cache_first)
        if not current_price or current_price <= 0:
            latest_h = hist[0] if hist else {}
            if not force and (self._seed_data.get(sym) or {}).get("price") and cache_first:
                current_price = float(self._seed_data[sym]["price"])
                price_source = "seed_cache"
            elif latest_h.get("pe") and latest_h.get("eps") and latest_h["pe"] > 0 and latest_h["eps"] > 0:
                current_price = round(float(latest_h["pe"]) * float(latest_h["eps"]), 0)
                price_source = "ssi_derived"
            elif latest_h.get("pb") and latest_h.get("bvps") and latest_h["pb"] > 0 and latest_h["bvps"] > 0:
                current_price = round(float(latest_h["pb"]) * float(latest_h["bvps"]), 0)
                price_source = "ssi_derived"
            else:
                live_p = self.fetch_latest_price_ssi(sym)
                if live_p and live_p > 0:
                    current_price = live_p
                    price_source = "ssi_live"
                elif (self._seed_data.get(sym) or {}).get("price"):
                    current_price = float(self._seed_data[sym]["price"])
                    price_source = "seed_cache" 
        review = self.get_review(sym)

        latest = hist[0] if hist else {}
        pe = latest.get("pe")
        pb = latest.get("pb")
        roe = latest.get("roe")
        de = latest.get("debt_to_equity")

        # Calculate EPS & BVPS from price + PE/PB if not provided directly
        eps = latest.get("eps")
        bvps = latest.get("bvps")
        if current_price and current_price > 0:
            if (not eps or eps <= 0) and pe and pe > 0:
                eps = round(current_price / pe, 0)
            elif eps and eps > 0:
                pe = round(current_price / eps, 2)
            if (not bvps or bvps <= 0) and pb and pb > 0:
                bvps = round(current_price / pb, 0)
            elif bvps and bvps > 0:
                pb = round(current_price / bvps, 2)

        # Multi-period ROE consistency (Moat proxy)
        roe_vals = [x["roe"] for x in hist if x.get("roe") is not None]
        avg_roe = round(sum(roe_vals) / len(roe_vals), 1) if roe_vals else roe
        roe_ge_15_ratio = (
            sum(1 for v in roe_vals if v >= 15.0) / len(roe_vals)
            if roe_vals else (1.0 if (roe is not None and roe >= 15.0) else 0.0)
        )

        # 1. Health Score (0-100) — industry-aware
        health_pts = 0
        if roe is not None:
            health_pts += 35 if roe >= 18 else (28 if roe >= 14 else (18 if roe >= 10 else 8))
        if is_fin:
            # For Banking/Securities: P/B + ROE stability instead of Debt/Equity
            if pb is not None:
                health_pts += 35 if pb <= 1.6 else (25 if pb <= 2.2 else 12)
            if roe_ge_15_ratio >= 0.7:
                health_pts += 30
            elif roe_ge_15_ratio >= 0.4:
                health_pts += 20
            else:
                health_pts += 10
        else:
            if de is not None:
                health_pts += 40 if de <= 0.6 else (30 if de <= 1.2 else (18 if de <= 2.0 else 6))
            if pb is not None:
                health_pts += 25 if pb <= 2.5 else (16 if pb <= 4.0 else 8)
        health_score = min(100, max(0, round(health_pts)))

        # 2. Moat Score (0-100)
        moat_pts = 0
        if avg_roe is not None:
            moat_pts += 45 if avg_roe >= 20 else (35 if avg_roe >= 15 else (20 if avg_roe >= 10 else 8))
        moat_pts += round(roe_ge_15_ratio * 35)
        if sym in SYMBOL_SECTOR_MAP:
            moat_pts += 20  # Top 3-5 industry leader bonus
        moat_score = min(100, max(0, round(moat_pts)))

        # 3. Intrinsic Value: Graham & Payback Time (Phil Town Rule #1)
        graham_value = None
        if eps and eps > 0 and bvps and bvps > 0:
            graham_value = round(math.sqrt(22.5 * eps * bvps), 0)

        sticker_price = None
        mos_price = None
        payback_years = None
        mos_discount_pct = None

        if eps and eps > 0:
            # Conservative growth estimate anchored to sustainable ROE (capped 8%..18%)
            g_est = max(0.08, min(0.18, ((avg_roe or 12.0) / 100.0) * 0.75))
            future_eps_10y = eps * ((1.0 + g_est) ** 10)
            future_pe = min(2.0 * (g_est * 100.0), 20.0)
            future_price_10y = future_eps_10y * future_pe
            # Discount back at MARR = 15%/yr
            sticker_price = round(future_price_10y / (1.15 ** 10), 0)
            mos_price = round(sticker_price * 0.5, 0)
            if current_price and current_price > 0 and sticker_price > 0:
                mos_discount_pct = round(((sticker_price - current_price) / sticker_price) * 100.0, 1)
                # Payback years = years for cumulative EPS growing at g_est to equal current_price
                cum = 0.0
                for yr in range(1, 21):
                    cum += eps * ((1.0 + g_est) ** yr)
                    if cum >= current_price:
                        payback_years = yr
                        break
                if payback_years is None:
                    payback_years = 20

        # Valuation Score (0-100)
        val_pts = 50
        if mos_discount_pct is not None:
            if mos_discount_pct >= 40:
                val_pts = 95
            elif mos_discount_pct >= 20:
                val_pts = 80
            elif mos_discount_pct >= 0:
                val_pts = 65
            elif mos_discount_pct >= -25:
                val_pts = 45
            else:
                val_pts = 25
        elif pe is not None and pb is not None:
            if pe * pb <= 22.5:
                val_pts = 85
            elif pe <= 15:
                val_pts = 70
            else:
                val_pts = 45

        # Industry-aware Buy Zone status + exact target buy prices from current price
        buy_zone_level = "unknown"
        buy_zone_label = "Chưa có giá / BCTC"
        target_good_price = None
        pct_to_good = None
        pct_to_mos = None
        if is_fin and bvps and bvps > 0:
            target_good_price = round(bvps * 1.65, 0)
            mos_price = round(bvps * 1.35, 0)
            if current_price and current_price > 0:
                pct_to_good = round(((target_good_price / current_price) - 1.0) * 100.0, 1)
                pct_to_mos = round(((mos_price / current_price) - 1.0) * 100.0, 1)
        elif sticker_price and sticker_price > 0:
            target_good_price = round(sticker_price * 0.75, 0)
            if current_price and current_price > 0:
                pct_to_good = round(((target_good_price / current_price) - 1.0) * 100.0, 1)
                pct_to_mos = round(((mos_price / current_price) - 1.0) * 100.0, 1)
        if is_fin and pb is not None and roe is not None:
            if roe >= 16.0 and pb <= 1.35:
                buy_zone_level = "mos_deep"
                buy_zone_label = f"Vùng gom P/B rẻ ({pb}x)"
            elif roe >= 14.0 and pb <= 1.85:
                buy_zone_level = "discount_good"
                buy_zone_label = f"P/B hợp lý ({pb}x)"
            elif pb <= 2.3:
                buy_zone_level = "fair"
                buy_zone_label = f"Quanh định giá ({pb}x)"
            else:
                buy_zone_level = "expensive"
                buy_zone_label = f"P/B cao ({pb}x)"
        elif mos_discount_pct is not None:
            if mos_discount_pct >= 50.0:
                buy_zone_level = "mos_deep"
                buy_zone_label = f"Rẻ hơn MOS ({mos_discount_pct:+.0f}%)"
            elif mos_discount_pct >= 25.0:
                buy_zone_level = "discount_good"
                buy_zone_label = f"Chiết khấu tốt ({mos_discount_pct:+.0f}%)"
            elif mos_discount_pct >= 0.0:
                buy_zone_level = "fair"
                buy_zone_label = f"Quanh Sticker ({mos_discount_pct:+.0f}%)"
            else:
                buy_zone_level = "expensive"
                buy_zone_label = f"Đắt hơn Sticker ({mos_discount_pct:+.0f}%)"

        total_score = round(health_score * 0.35 + moat_score * 0.40 + val_pts * 0.25)
        if not hist:
            grade = "Chưa có dữ liệu SSI"
        elif total_score >= 78:
            grade = "Hạng A (Đầu ngành chuẩn)"
        elif total_score >= 60:
            grade = "Hạng B (Theo dõi sát)"
        else:
            grade = "Hạng C (Chờ cải thiện)"

        return {
            "symbol": sym,
            "sector_id": sec["id"],
            "sector_name": sec["name"],
            "is_leader": sym in SYMBOL_SECTOR_MAP,
            "is_financial": is_fin,
            "current_price": current_price,
            "price_source": price_source,
            "pe": pe,
            "pb": pb,
            "roe": roe,
            "avg_roe": avg_roe,
            "debt_to_equity": de,
            "eps": eps,
            "bvps": bvps,
            "health_score": health_score,
            "moat_score": moat_score,
            "valuation_score": val_pts,
            "total_score": total_score,
            "grade": grade,
            "graham_value": graham_value,
            "sticker_price": sticker_price,
            "mos_price": mos_price,
            "mos_discount_pct": mos_discount_pct,
            "payback_years": payback_years,
            "buy_zone_level": buy_zone_level,
            "buy_zone_label": buy_zone_label,
            "target_good_price": target_good_price,
            "pct_to_good": pct_to_good,
            "pct_to_mos": pct_to_mos,
            "history": hist[:8],
            "review": review,
        }
