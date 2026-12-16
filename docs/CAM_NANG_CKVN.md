# Cẩm nang Thuật ngữ, Chỉ số & Quy trình Tối ưu Chứng khoán Việt Nam (MIS Quant Lab)

Tài liệu hệ thống hóa toàn bộ kiến thức nền tảng từ **Kinh tế vĩ mô → Phân loại Ngành → Cơ bản & Định giá (Payback Time / Graham) → Kỹ thuật & Chiến lược Sách → Luật Thực chiến CKVN & Tối ưu Backtest**, dùng làm bộ tiêu chuẩn đào tạo, rà soát và nâng cấp hệ thống giao dịch.

---

## Phần 1. Khung Phân loại 7 Ngành Nền tảng Việt Nam (10–30 năm)

Không thể dùng chung một bộ chỉ số tài chính cho mọi doanh nghiệp (ví dụ: Ngân hàng kinh doanh tiền nên `Nợ/VCSH` luôn cao, không thể chấm giống doanh nghiệp sản xuất). Trong giai đoạn Việt Nam hướng tới nước thu nhập cao (2025–2055), hệ thống chia 7 nhóm ngành nền tảng với thước đo riêng:

| Nhóm ngành | Vai trò nền tảng (10–30 năm) | Chỉ số Sức khỏe & Moat đặc thù | Định giá chuẩn | Top Đầu ngành tham chiếu |
| :--- | :--- | :--- | :--- | :--- |
| **1. Ngân hàng** | Mạch máu cấp vốn cho GDP & nâng hạng thị trường | `ROE > 15%`, `CASA` (tiền gửi không kỳ hạn), `NPL < 1.5%`, `LLR` (bao phủ nợ xấu) `> 100%`, `CAR` | **P/B so với ROE** | VCB, ACB, MBB, TCB, CTG |
| **2. Công nghệ – Viễn thông** | Kinh tế số, AI, Data Center, 5G, xuất khẩu phần mềm | `ROIC/ROE > 20%`, tăng trưởng doanh thu/LN kép, `FCF` dương, doanh thu ngoại tệ | **P/E, PEG & Payback Time** | FPT, CTR, CMG, FOX |
| **3. BĐS KCN & Cảng biển** | Đón dòng vốn FDI *China+1* & xuất nhập khẩu | Quỹ đất sạch thương phẩm, Người mua trả tiền trước, Tiền mặt ròng, Sản lượng TEU | **RNAV, EV/EBITDA, P/B** | IDC, KBC, SZC, GMD, HAH |
| **4. Công nghiệp Nền tảng & Điện** | Đầu tư công (cao tốc, sân bay, đường sắt) & Điện VIII | Thị phần #1, Giá vốn biên thấp, `Nợ/EBITDA` giảm dần sau chu kỳ CapEx | **P/B chu kỳ & EV/EBITDA** | HPG, DGC, REE, PC1, BMP |
| **5. Bán lẻ & Tiêu dùng** | Hưởng lợi 100 triệu dân & tầng lớp trung lưu tăng | Tăng trưởng/cửa hàng (`SSSG`), Vòng quay tồn kho, `OCF/LNST > 1` | **P/E, EV/Sales & Payback** | MWG, PNJ, VNM, FRT, MSN |
| **6. Chứng khoán** | Đón sóng nâng hạng FTSE/MSCI & thanh khoản | Thị phần môi giới, Dư nợ Margin/VCSH, Chất lượng danh mục tự doanh `FVTPL` | **P/B theo chu kỳ** | SSI, VCI, HCM, VND, MBS |
| **7. BĐS Dân cư (Chọn lọc)** | Đô thị hóa vệ tinh (chỉ chọn pháp lý sạch) | Quỹ đất sạch pháp lý, Người mua trả tiền trước, `Nợ vay/VCSH` thấp | **P/B & RNAV chiết khấu** | VHM, NLG, KDH |

---

## Phần 2. Thuật ngữ Cơ bản, Con hào Kinh tế & Định giá Nội tại

### 2.1. Sức khỏe Tài chính & Chất lượng Lợi nhuận
- **EPS (Earning Per Share)**: Lợi nhuận sau thuế trên mỗi cổ phiếu. Cần theo dõi tốc độ tăng trưởng kép **CAGR 3–5 năm** thay vì chỉ nhìn 1 quý đột biến.
- **BVPS (Book Value Per Share)**: Giá trị sổ sách trên mỗi cổ phiếu (`Vốn chủ sở hữu / Số lượng CP lưu hành`).
- **P/E (Price / EPS)**: Số năm thu hồi vốn nếu lợi nhuận đứng yên. Cần so với tốc độ tăng trưởng `g` (**PEG = P/E ÷ g**, `PEG < 1` thường hấp dẫn).
- **P/B (Price / BVPS)**: Thị giá so với giá trị sổ sách. Cực kỳ quan trọng với **Ngân hàng, Chứng khoán, Thép, BĐS** (ví dụ: Ngân hàng `ROE 20%` mà `P/B ≤ 1.3–1.5x` thường là vùng gom tốt).
- **ROE & ROIC**:
  - `ROE = Lợi nhuận sau thuế / Vốn chủ sở hữu`: Đo hiệu quả sinh lời trên vốn cổ đông. Chuẩn đầu ngành nên duy trì **≥ 15%/năm** liên tục nhiều năm.
  - `ROIC`: Đo hiệu quả trên **tổng vốn đầu tư (gồm cả nợ vay)** — tránh ảo giác ROE cao nhờ vay nợ quá mức.
- **Nợ vay / VCSH (Debt to Equity)**: Với doanh nghiệp phi tài chính, an toàn thường **`< 1.0`** (nếu đang mở rộng nhà máy lớn cần kiểm tra `Nợ vay ròng / EBITDA < 3`).
- **OCF / LNST & FCF (Free Cash Flow)**:
  - `OCF / LNST ≥ 0.8–1.0`: Chứng minh lợi nhuận thu được bằng **tiền thật**, không phải "lãi giấy" nằm trên khoản phải thu hay tồn kho.
  - `FCF = OCF - CapEx`: Dòng tiền tự do dùng để trả nợ, chia cổ tức tiền mặt và tái đầu tư.

### 2.2. Con hào Kinh tế (Economic Moat)
Lợi thế cạnh tranh bền vững giúp doanh nghiệp giữ biên lợi nhuận cao trước đối thủ, gồm 5 dạng chính:
1. **Thương hiệu & Quyền định giá** (VNM, PNJ): Khách hàng sẵn sàng trả giá cao hơn hoặc trung thành lâu dài.
2. **Chi phí chuyển đổi cao** (FPT, hệ thống lõi Ngân hàng): Khách hàng rất ngại đổi nhà cung cấp vì rủi ro gián đoạn vận hành.
3. **Lợi thế Quy mô / Chi phí thấp nhất** (HPG, MWG): Sản lượng khổng lồ giúp giá thành rẻ hơn đối thủ nhỏ.
4. **Độc quyền / Hạ tầng tự nhiên** (Cảng biển GMD, Điện/Nước REE, KCN vị trí độc tôn).
5. **Hiệu ứng Mạng lưới**: Càng nhiều người dùng thì nền tảng càng giá trị.

### 2.3. Định giá Nội tại: Payback Time (Rule #1) & Graham
- **Sticker Price (Giá trị thực dự kiến)**:
  1. Lấy `EPS` hiện tại và tốc độ tăng trưởng bảo thủ `g` (neo theo ROE bền vững, thường giới hạn `8%–18%/năm`).
  2. Phóng chiếu `EPS` sau 10 năm: $\text{EPS}_{10} = \text{EPS}_0 \times (1 + g)^{10}$.
  3. Nhân với `P/E` tương lai bảo thủ: $\text{P/E}_{10} = \min(2 \times g \times 100,\; 20)$.
  4. Chiết khấu ngược về hiện tại với suất sinh lời kỳ vọng **15%/năm**: $\text{Sticker Price} = \frac{\text{EPS}_{10} \times \text{P/E}_{10}}{1.15^{10}}$.
- **Giá MOS 50% (Margin of Safety — Biên an toàn)**: Bằng **`50% × Sticker Price`**. Mua dưới hoặc gần vùng này giúp triệt tiêu sai số dự báo.
- **Payback Time (Thời gian hoàn vốn)**: Số năm để tổng EPS tích lũy (tăng trưởng theo `g`) bằng với thị giá hiện tại. Chuẩn đầu tư giá trị tìm mã có **Payback Time ≤ 8 năm**.
- **Giá trị Graham (Graham Number)**: $\sqrt{22.5 \times \text{EPS} \times \text{BVPS}}$, tương ứng chuẩn an toàn `P/E ≤ 15` và `P/B ≤ 1.5` (`P/E × P/B ≤ 22.5`).

---

## Phần 3. La bàn Vĩ mô Tiền tệ Việt Nam & Quy mô Vốn

Tại Việt Nam, thanh khoản hệ thống ngân hàng quyết định 70% xu hướng lớn của VNINDEX. Cần theo dõi 3 đường lãi suất mỗi ngày:

1. **Lãi suất qua đêm Liên ngân hàng (LNH ★ — Nhạy nhất)**: Đo độ căng/thừa thanh khoản ngắn hạn giữa các ngân hàng. Khi LNH vọt lên sát hoặc vượt trần lãi suất điều hành và kéo dài là tín hiệu dòng tiền bắt đầu thắt chặt.
2. **Lãi suất Điều hành NHNN (Tái cấp vốn / OMO)**: Định hướng chính sách tiền tệ cấp vĩ mô.
3. **Lãi suất Huy động 12 tháng (Ngân hàng Thương mại)**: Chi phí vốn đầu vào trực tiếp cạnh tranh với kênh chứng khoán; khi lãi suất tiết kiệm tăng mạnh, dòng tiền cá nhân có xu hướng rút khỏi cổ phiếu.

**Quy tắc điều tiết Quy mô Vốn theo 3 Pha**:
- **Pha 1–2 (Tiền rẻ & Bơm tín dụng — Giải ngân 100%)**: Lãi suất điều hành thấp (~4.5%), LNH qua đêm `< 2.5–4.5%`, tín dụng tăng trưởng tốt.
- **Pha 3A (Cảnh báo sớm đảo chiều — Hạ còn 50%)**: LNH vượt 4.5% kéo dài, NHNN hút ròng tín phiếu, P/E VNINDEX nóng (`> 16.5x`).
- **Pha 3B–4 (Thắt chặt & Chiết khấu — Phòng thủ 20%)**: Tăng lãi suất điều hành, siết room tín dụng, VNINDEX thủng `EMA(50)/EMA(200)`.

---

## Phần 4. Chỉ báo Kỹ thuật & 6 Bộ Chiến lược Chuẩn Sách

### 4.1. Các Chỉ báo Kỹ thuật trong MIS Quant Lab
- **EMA(20), EMA(50), EMA(150), EMA(200)**: Đường trung bình hàm mũ phản ứng nhanh với xu hướng. `Giá > EMA(200)` xác nhận xu hướng tăng dài hạn; `EMA(20)` cắt lên `EMA(50)` là giao cắt vàng ngắn-trung hạn.
- **RSI(14) Đa khung (Ngày / Tuần / Tháng)**: Đo sức mạnh tương đối (`0–100`). `< 30` là quá bán (vùng chiết khấu sâu), `40–60` là vùng tích lũy/kéo ngược lành mạnh trong uptrend, `> 70` là quá mua dễ điều chỉnh.
- **MFI(14) (Money Flow Index)**: Giống RSI nhưng có trọng số **khối lượng** — xác nhận tiền thật vào hay kéo giá thanh khoản thấp.
- **CMF(20) (Chaikin Money Flow)**: Đo áp lực mua/bán ròng dựa trên vị trí giá đóng cửa trong biên độ phiên nhân với khối lượng (`CMF > 0` là tổ chức/dòng tiền lớn gom ròng).
- **RS vs VNINDEX (% Sức mạnh tương đối)**: Mức tăng giá của cổ phiếu trừ đi mức tăng của VNINDEX trong cùng chu kỳ (20 phiên). Cổ phiếu dẫn dắt luôn có `RS > 0` và tạo đáy trước thị trường chung.
- **BB Width (%)**: Độ rộng dải Bollinger — càng thu hẹp (`< 8–12%`) chứng tỏ cổ phiếu đang **siết nền (VCP)** trước khi bùng nổ.
- **ATR(14)**: Biên độ dao động trung bình thực tế, dùng để đặt **Trailing Stop linh hoạt** (`2x–3x ATR`) tránh bị rũ bỏ oan bởi nhiễu ngắn hạn.

### 4.2. Nguyên lý 6 Bộ Chiến lược Sách
1. **Minervini SEPA + VCP**: Chỉ mua cổ phiếu trong **Giai đoạn 2 Tăng trưởng** (`Giá > EMA50 > EMA150 > EMA200` và `EMA200` dốc lên), nền giá thu hẹp biên độ (`BB Width` nhỏ), tiệm cận đỉnh 52 tuần (`> -15%`) và nổ khối lượng; cắt lỗ kỷ luật `-7%` hoặc Trailing Stop.
2. **O'Neil CANSLIM Leader**: Tập trung cổ phiếu mạnh hơn VNINDEX (`RS > 0`), có dòng tiền tổ chức gom (`CMF > 0`), bùng nổ khối lượng (`> 1.5x MA20`).
3. **Weinstein Stage Analysis**: Đánh theo sóng lớn khi giá vượt nền lên trên `EMA(150)/EMA(200)` kèm `ADX > 20`; giữ hết sóng đến khi thủng đường xu hướng hoặc chạm Trailing Stop.
4. **Graham Biên An Toàn**: Mua bắt đáy giá trị khi thị giá chiết khấu sâu dưới `EMA(200)` (`< -10%` đến `-15%`) kèm `RSI(14) < 35–40` ở những doanh nghiệp đầu ngành đã qua vòng lọc Cơ bản.
5. **Buffett Tích sản Chất lượng**: Gom cổ phiếu Hạng A khi thị trường chung hoảng loạn (`RSI < 40`, `CMF` bắt đầu dương trở lại) và nắm giữ dài hạn theo xu hướng lớn.
6. **Dòng tiền ATC (CMF + Volume)**: Bám sát dấu chân dòng tiền lớn vào cuối phiên (`CMF > 0.05` + `Vol > 1.5x MA20`), kết hợp chốt lời từng phần theo mốc.

---

## Phần 5. Luật Thực chiến CKVN & Chỉ số Đánh giá Backtest

### 5.1. Ràng buộc Thực tế Thị trường Việt Nam
- **Chống nhìn trước (Anti Look-Ahead)**: Tín hiệu chỉ chốt sau khi nến đóng cửa, giá khớp lệnh tính tại **giá mở cửa phiên kế tiếp**.
- **Khóa hàng `T+2.5`**: Cổ phiếu mua ở phiên `T` chỉ được phép bán từ **phiên chiều `T+2`** (trên khung `1D`, khóa tối thiểu `2–3` phiên kể cả khi chạm Stop Loss).
- **Lô `100` cổ phiếu**: Khối lượng mua làm tròn xuống bội số của `100` cổ phiếu.
- **Khóa sàn (Floor Lock)**: Nếu phiên bán bị **giảm kịch sàn mất thanh khoản** (`HOSE -7%`, `HNX -10%`, `UPCOM -15%`), lệnh thoát bị chặn sang phiên tiếp theo — phản ánh đúng rủi ro thực tế ở VN.
- **Phí & Thuế mặc định**: Phí mua `0.15%`, phí bán `0.15%`, thuế bán `0.10%`, trượt giá `0.05%`.

### 5.2. Thước đo Tối ưu Cấu hình (Màn 2 → Màn 3)
- **ROI vs Buy & Hold**: Chiến lược tốt phải **thắng Buy & Hold** hoặc có **MDD thấp hơn hẳn** khi thị trường sập.
- **MDD (Max Drawdown)**: Mức sụt giảm vốn tối đa từ đỉnh xuống đáy (`< 25–30%` là mức quản trị tốt).
- **Profit Factor (PF = Tổng lãi / Tổng lỗ)**: Lý tưởng **`≥ 1.5 – 2.0`**.
- **MAE (Max Adverse Excursion)**: Mức lỗ tạm thời sâu nhất của các lệnh thắng — dùng để **tối ưu điểm đặt Stop Loss** (không đặt quá chặt làm gãy lệnh thắng, cũng không thả nổi).
- **MFE (Max Favorable Excursion)**: Mức lãi đỉnh từng đạt trước khi thoát — dùng để **tối ưu Take Profit / Trailing Stop**.
- **Walk-Forward OOS 30% (Out-of-Sample)**: Kiểm chứng lại cấu hình trên **30% dữ liệu gần nhất** chưa từng dùng để tối ưu, tránh bẫy *overfitting* (chỉ đẹp trong quá khứ).

---

## Phần 6. Quy trình Đào tạo & Cải tiến Hệ thống (SOP 5 Bước)

1. **Bước 1 — Lọc Ngành & Đầu ngành (Màn 0 → Phân loại Ngành)**: Chọn 3–5 mã đầu ngành thuộc nhóm hưởng lợi chu kỳ 10–30 năm, đạt **Hạng A/B**, có **Con hào & Vùng giá mua hợp lý (MOS / P/B rẻ)**.
2. **Bước 2 — Soi Bối cảnh Vĩ mô (La bàn Lãi suất)**: Xác định hệ số quy mô vốn (`100%` / `50%` / `20%`) dựa trên lãi suất LNH, điều hành và huy động 12T.
3. **Bước 3 — Kiểm định Chiến lược (Màn 1 → Màn 2)**: Chạy tối ưu trên dữ liệu 3–5 năm, lọc cấu hình có **≥ 5–10 lệnh**, **PF ≥ 1.5**, **OOS 30% dương**, và kiểm tra hiệu suất qua **6 con sóng VNINDEX** ở Màn 3.
4. **Bước 4 — Tinh chỉnh bằng MAE/MFE & Màn 2B**: Nếu thấy MFE trung bình cao (+20%) nhưng lãi chốt thấp (+8%), nới Trailing Stop hoặc dùng Chốt lời từng phần (`TP1/TP2/TP3`). Nếu MAE lệnh thắng chỉ `-4%`, siết Stop Loss về `-6%` để giảm MDD.
5. **Bước 5 — Thực chiến & Nhật ký (Màn 4)**: Đưa cấu hình tốt nhất vào Live Tracker nhận cảnh báo Telegram khi nến đóng, ghi nhận vị thế thật để hệ thống nhắc đúng mốc hàng về `T+2.5`.
