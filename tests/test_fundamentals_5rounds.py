from fastapi.testclient import TestClient
from app import app


def run_five_rounds():
    client = TestClient(app)

    ui_resp = client.get("/vnstock")
    assert ui_resp.status_code == 200
    html = ui_resp.text
    assert "Chưa có giá 1D" not in html, "Old string still present!"
    for marker in [
        "Sức khỏe ⓘ",
        "Con hào ⓘ",
        "Sticker Price ⓘ",
        "Mốc mua đẹp từ giá hiện tại",
        "Sức khỏe (0–100):",
    ]:
        assert marker in html, f"Missing UI marker: {marker}"
    print("UI HTML check OK.")

    test_rounds = [
        ("Lan 1 - Ngan hang", {"sector_id": "banking"}),
        ("Lan 2 - Cong nghe - Vien thong", {"sector_id": "tech_telecom"}),
        ("Lan 3 - Cong nghiep, Vat lieu & Dien", {"sector_id": "industry_infra_energy"}),
        ("Lan 4 - Ban le & Tieu dung", {"sector_id": "retail_consumer"}),
        ("Lan 5 - Ma le VCB + Ho so + Excel", {"symbol": "VCB"}),
    ]

    for label, payload in test_rounds:
        r = client.post("/api/vnstock/scan-fundamentals", json=payload)
        assert r.status_code == 200, f"{label} HTTP {r.status_code}"
        results = r.json().get("results") or []
        assert len(results) > 0, f"{label} empty results!"
        print(f"\n=== {label} ({len(results)} ma) ===")
        for item in results:
            assert item["current_price"] and item["current_price"] >= 1500, (
                f"Bad price for {item['symbol']}: {item['current_price']}"
            )
            assert item["pe"] is not None and item["pb"] is not None and item["roe"] is not None
            assert item["sticker_price"] is not None and item["mos_price"] is not None
            assert item["target_good_price"] is not None and item["payback_years"] is not None
            assert len(item["history"]) > 0
            print(
                f"  {item['symbol']:<4} | Gia: {int(item['current_price']):>7,}d | P/E: {item['pe']:>5} | "
                f"P/B: {item['pb']:>4} | ROE: {item['roe']:>5}% | SK: {item['health_score']:>2}/100 | "
                f"CH: {item['moat_score']:>2}/100 | Sticker: {int(item['sticker_price']):>7,}d | "
                f"Dep: {int(item['target_good_price']):>7,}d ({item['pct_to_good']:+}%) | "
                f"MOS: {int(item['mos_price']):>7,}d | Payback: {item['payback_years']}n | {len(item['history'])} ky"
            )

        if payload.get("symbol") == "VCB":
            rev_resp = client.post(
                "/api/vnstock/company-review",
                json={
                    "symbol": "VCB",
                    "moat_type": "Thương hiệu & Quyền định giá",
                    "management_score": 5,
                    "catalysts_1_3y": "Tin dung ban le & CASA dan dau",
                    "risks_thesis_breaker": "No xau tang manh",
                    "custom_note": "Test Round 5",
                },
            )
            assert rev_resp.status_code == 200 and rev_resp.json()["review"]["management_score"] == 5
            xls_resp = client.post("/api/vnstock/export-fundamentals-excel", json={"results": results})
            assert xls_resp.status_code == 200 and xls_resp.content[:2] == b"PK"
            print("  -> Luu Ho so SQLite & Xuat Excel (.xlsx) OK!")

    print("\nALL 5 TEST ROUNDS PASSED 100%!")


if __name__ == "__main__":
    run_five_rounds()
