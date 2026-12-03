# Workspace Rules & Skills Hub (Antigravity & Gemini)

Hệ thống quy chuẩn và kỹ năng cào / làm giàu dữ liệu tự động cho workspace.

---

## 🧭 Danh Mục Kỹ Năng Chuyên Biệt (`.agents/skills/`)

Toàn bộ các quy trình phức tạp đã được module hóa thành các Skill độc lập:

| Skill | Đường dẫn | Mô tả & Cú pháp kích hoạt |
| :--- | :--- | :--- |
| **`data-standards`** | [`.agents/skills/data-standards/SKILL.md`](file:///d:/glc/nail%20uc/.agents/skills/data-standards/SKILL.md) | **Quy chuẩn cốt lõi**: CSV UTF-8 with BOM (`utf-8-sig`), KHÔNG EXCEL, SĐT luôn có `'`, làm sạch Email `%20`, `headless=False`, lưu tăng dần `mode='a'`. |
| **`crawl-mail`** | [`.agents/skills/crawl-mail/SKILL.md`](file:///d:/glc/nail%20uc/.agents/skills/crawl-mail/SKILL.md) | **Bóc Tách Email Đa Tầng Bản Địa Hóa**:<br>Bắt buộc tham khảo folder `crawlmail/`, ưu tiên thẻ `<a>` thực tế trên DOM (Priority 10), bộ từ khóa/subpaths chuyên biệt từng quốc gia (.sk, .cz, .de, .no, .pl...), tránh bỏ sót email vô nghĩa. |
| **`scrape-maps`** | [`.agents/skills/scrape-maps/SKILL.md`](file:///d:/glc/nail%20uc/.agents/skills/scrape-maps/SKILL.md) | **Cào Google Maps Đa Quốc Gia**:<br>Kích hoạt: `Tôi muốn cào thị trường [Quốc gia], từ khoá lọc là [X, Y, Z...]`. Tự sinh trọn gói 5 module cào từ A-Z. |
| **`scrape-hotel`** | [`.agents/skills/scrape-hotel/SKILL.md`](file:///c:/Users/PC/.gemini/antigravity-ide/scratch/nail-uc-main/.agents/skills/scrape-hotel/SKILL.md) | **Đặc Thù Ngành Khách Sạn / Lưu Trú**:<br>Khử trùng bằng Google Place ID (`0x...:0x...`), selector Category đa năng kèm wait loop, bộ lọc `ALLOWED_CATEGORIES`, **tiền xử lý lọc triệt để OTA / Aggregator trước khi cào mail**, nhận diện Permanently Closed. |
| **`enrich-maps`** | [`.agents/skills/enrich-maps/SKILL.md`](file:///d:/glc/nail%20uc/.agents/skills/enrich-maps/SKILL.md) | **Làm Giàu Dữ Liệu Bằng Google Maps**:<br>Kích hoạt: `Tôi muốn làm giàu data [tên file CSV hoặc dữ liệu này] bằng ggmap`. So khớp tên nghiêm ngặt, bóc tách SĐT & Web, quét email B2B, lưu tăng dần. |

---

## ⚡ Các Lệnh Kích Hoạt Nhanh (One-Command Triggers)

### 1. Cào thị trường mới trên Google Maps:
> **"Tôi muốn cào thị trường `[Quốc gia]`, từ khoá lọc là `[Từ khoá 1, Từ khoá 2...]`"**  
- Hệ thống tự kích hoạt skill [`scrape-maps`](file:///d:/glc/nail%20uc/.agents/skills/scrape-maps/SKILL.md) (và [`scrape-hotel`](file:///d:/glc/nail%20uc/.agents/skills/scrape-hotel/SKILL.md) nếu là khách sạn), sinh trọn gói:
  1. `src/locations_<country>.py`
  2. `src/config_<industry>_<country>.py`
  3. `src/scraper_<industry>_<country>.py`
  4. `crawlmail/preprocess_csv_*.py` + `formatters/format_*.py`
  5. `runners/run_<industry>_<country>.bat`

### 2. Làm giàu dữ liệu cho file CSV có sẵn:
> **"Tôi muốn làm giàu data `[tên file CSV]` bằng ggmap"**  
- Hệ thống tự kích hoạt skill [`enrich-maps`](file:///d:/glc/nail%20uc/.agents/skills/enrich-maps/SKILL.md), tự đọc cấu trúc CSV, sinh ngay:
  1. Script enrich: `crawlmail/enrich_maps_<dataset>.py`
  2. Launcher 1-Click: `runners/run_enrich_maps_<dataset>.bat`

### 3. Cào / Quét lại Email tối ưu theo quốc gia:
> **"Tôi muốn cào/quét email cho `[tên file CSV]`"**
- Hệ thống tự kích hoạt skill [`crawl-mail`](file:///d:/glc/nail%20uc/.agents/skills/crawl-mail/SKILL.md), tham chiếu các module trong `crawlmail/`, áp dụng bộ từ khóa menu + subpaths bản địa của quốc gia đó (`.sk`, `.de`, `.pl`, `.no`...), thiết lập ưu tiên Priority 10 cho link thật trên DOM và quét sâu 8-10 subpages.

---

## 📌 Tóm Tắt Quy Chuẩn Cốt Lõi (Áp Dụng Cho Mọi Script)

1. **CSV ONLY**: Tuyệt đối không xuất `.xlsx`/`.xls`. Luôn dùng CSV UTF-8 with BOM (`utf-8-sig`).
2. **SĐT Có Nháy Đơn**: `phone = f"'{phone}" if phone and not phone.startswith("'") else phone`.
3. **Bộ Chấm Điểm Tuyển Chọn 1 Mail Giá Trị Nhất & Lọc Mail Rác (BẮT BUỘC NHƯ SĐT CÓ NHÁY ĐƠN `'`)**:
   - **Lọc bỏ 100% mail rác/template & làm sạch triệt để khoảng trắng lạ**:
     * **Tuyệt đối không để lẫn `\u00a0` (non-breaking space / `&nbsp;` / `\xa0`)**: Decode URL và cắt sạch 100% các ký tự ẩn nguy hiểm: `\u00a0`, `\xa0`, `&nbsp;`, `%20`, zero-width space `\u200b`, `\ufeff`, dấu cách thừa hoặc tiền tố `20` do decode sót (`clean_email`).
     * **Loại bỏ hoàn toàn email demo/placeholder của theme và web developer**: `youremail@...`, `your-email@...`, `yourname@...`, `yourcompany@...`, `someone@...`, `john.doe@...`, `user@domain.com`, `name@...`, `example@...`, `domain@...`, `yourdomain.com`, `email@email.com`.
     * **Loại bỏ mail hệ thống/tracking & mail sàn danh bạ địa phương**: `sentry@...`, `wix@...`, `wixpress@...`, `wordpress@...`, `no-reply@...`, `donotreply@...`, `privacy@...`, `gdpr@...`, `localservices.be`, `bizbook.be`, `pagesdor.be`, `goudengids.be`.
   - **Bắt buộc có hàm chấm điểm (`score_email_b2b`) tối ưu cho B2B Manpower Agency (Môi giới lao động B2B)**: Khi website có nhiều email, **PHẢI CHẤM ĐIỂM ĐỂ GIỮ LẠI DUY NHẤT 1 EMAIL CÓ GIÁ TRỊ NHẤT**:
     * Trùng domain website (+50đ)
     * **Ưu tiên số 1 - Bộ phận Nhân sự / Tuyển dụng / Việc làm**: `praca@`, `kariera@`, `hr@`, `personalne@`, `jobs@`, `recruitment@`, `nabor@`, `career@` (+50đ - trúng đích 100% người tuyển dụng)
     * **Ưu tiên số 2 - Ban Giám Đốc / Lãnh đạo điều hành**: `vedenie@`, `riaditel@`, `konatel@`, `ceo@`, `director@`, `manager@`, `obchod@`, `sales@` (+45đ - người quyết định ký hợp đồng cung ứng)
     * **Ưu tiên số 3 - Cổng liên hệ chính thức / Bộ phận thông tin**: `info@`, `kontakt@`, `contact@`, `office@`, `biuro@`, `sekretariat@`, `recepcia@`, `kancelaria@` (+40đ - đầu mối kết nối B2B chính thức)
     * Email đích danh cá nhân theo domain riêng: `ten.ho@domain.com` (+25đ)
     * Webmail miễn phí: `@gmail.com`, `@seznam.cz`, `@zoznam.sk`... (+10đ, chỉ dùng khi không có mail domain)
     * Email kỹ thuật / hỗ trợ chung / kế toán: `support@`, `admin@`, `servis@`, `faktury@` (+5đ)
     * Email rác / template / crawler trap: 0 điểm (loại bỏ tuyệt đối).
   - Đầu ra cột `Email` trong tệp CSV Cold Mail chỉ được lưu **DUY NHẤT 1 EMAIL TỐI ƯU NHẤT**.
   - **Luôn đẩy công ty có Email lên đầu danh sách**: Mọi script chuẩn hóa/format đầu ra (`_formatted.csv`, `_ColdMail.csv`) BẮT BUỘC phân loại `with_email + without_email` để 100% doanh nghiệp có email nằm ngay các dòng đầu tiên, không để dòng trống mail xen kẽ phía trên.
4. **Bật Trình Duyệt Thực Tế (`headless=False`)**: Viewport tối thiểu `1280x800` để USER quan sát trực quan tiến độ và dễ dàng xử lý Captcha khi có chuông báo `\a`.
5. **Lưu Tăng Dần (Incremental Auto-Save) & Checkpoint**: Ghi ngay vào CSV sau mỗi vài dòng cào được (`mode='a'` kèm `flush()`) và lưu cache JSON để hỗ trợ Resume 100%, không cào lại từ đầu.
6. **Lọc Trùng Lặp Triệt Để Trên File Chính (`2COL`) & Loại Trừ Domain Rác**:
   - File **`[CC]_[IND4]_[SRC4]_2COL.csv`** là bản chính người dùng sử dụng trực tiếp nên **BẮT BUỘC** khử trùng lặp triệt để trước khi xuất: trùng `Công ty + Địa chỉ`, trùng `Email` (chỉ giữ 1 dòng chất lượng nhất cho mỗi email), trùng `Công ty + SĐT`, đồng thời làm sạch ký tự icon Google Maps (`\ue0c8`, `\n`) trong `Địa chỉ`.
   - Lọc bỏ các mạng xã hội và thư bạ (`facebook`, `instagram`, `linkedin`, `google.com/maps`, `yellowpages`, `proff.no`, `localservices.be`, `goudengids.be`, `pagesdor.be`, `bizbook.be`...).
7. **Bóc Tách Email Đa Tầng Bản Địa Hóa (Tham Khảo `crawlmail/`)**:
   - **Luôn Tham Khảo `crawlmail/`**: Tái sử dụng logic decode Cloudflare, obfuscated regex và cache domain đã giải mã.
   - **Bản Địa Hóa Theo Quốc Gia**: Sử dụng đúng từ khóa menu và subpaths của quốc gia mục tiêu (`kontakt`, `kontakt.html`, `o-nas`, `impressum`, `kontakt-oss`...), bao gồm cả đuôi tĩnh `.html`, `.php`.
   - **Ưu Tiên Link Thật (Priority 10)**: Link tìm thấy trong thẻ `<a>` trên DOM menu luôn được duyệt đầu tiên; đường dẫn đoán mò chỉ có Priority 2 làm dự phòng. Chuẩn hóa khử trùng lặp slash và quét sâu 8–10 trang con.
   - **Fallback Đa Tầng**: Nếu Website không có mail, tự động quét Facebook Fanpage (`facebook.com/...`) và Google Maps.
8. **Quy Chuẩn File Launcher Batch (`.bat`) Trên Windows**:
   - **TUYỆT ĐỐI KHÔNG dùng ký tự `&` trần**: Trong CMD, `&` là toán tử nối lệnh (command chaining). Viết `Scraper & Enrichment` sẽ khiến CMD tách `Enrichment` thành một lệnh độc lập và báo lỗi `'Enrichment' is not recognized`. Hãy dùng `and`, `+` hoặc escape `^&`.
   - **TUYỆT ĐỐI KHÔNG dùng tiếng Việt có dấu trong `.bat`**: Windows CMD xử lý ký tự UTF-8 đa byte (multibyte) làm lệch offset con trỏ đọc file (file seek pointer desync), khiến các dòng lệnh bên dưới bị nuốt/cắt cụt ký tự đầu (ví dụ `python src\...` bị nuốt thành `'aper_...py'`, `cd /d` bị nuốt thành `'~dp0\.."'`). File `.bat` bắt buộc dùng tiếng Anh hoặc tiếng Việt KHÔNG DẤU thuần ASCII.
9. **Luôn Kèm Câu Lệnh Chạy Terminal Cho Người Dùng IDE**:
   - USER làm việc trực tiếp bên trong IDE (Antigravity IDE / VS Code) và chạy qua Terminal tích hợp. Khi tạo file launcher batch (`.bat`) hoặc đề xuất chạy tác vụ, **LUÔN LUÔN** cung cấp sẵn cú pháp lệnh để copy-paste trực tiếp vào Terminal:
     * **PowerShell**: `.\runners\<file>.bat` hoặc `cmd /c runners\<file>.bat`
     * **CMD**: `runners\<file>.bat`
     * **Lệnh Python trực tiếp**: `.venv\Scripts\python.exe <script.py>`
10. **Quy Chuẩn Đặt Tên File 17 Ký Tự Cố Định (`[CC]_[IND4]_[SRC4]_[STG4].csv`)**:
    - Để tránh bão hòa file và nhận diện ngay trong 1 giây, mọi file dữ liệu bắt buộc tuân thủ cấu trúc 4 khối cố định (độ dài đúng 17 ký tự):
      * **`CC` (2 ký tự Quốc gia)**: `SK` (Slovakia), `AU` (Úc), `NO` (Na Uy), `FI` (Phần Lan), `PL` (Ba Lan), `DE` (Đức), `TW` (Đài Loan)...
      * **`IND4` (4 ký tự Ngành)**: `AUTO` (Ô tô), `AGCY` (Agency môi giới), `MANU` (Sản xuất), `HOTL` (Khách sạn), `FARM` (Nông trại), `MEAT` (Thực phẩm), `CNST` (Xây dựng), `PRIN` (Principal DMW).
      * **`SRC4` (4 ký tự Nguồn cào)**: `GMAP` (Google Maps), `WEBD` (Web danh bạ do user cấp link), `ZLAT` (Zlaté Stránky), `DMWP` (DMW Philippines), `ENRC` (Làm giàu đa nguồn).
      * **`STG4` (4 ký tự Giai đoạn)**:
        + `0RAW`: File thô vừa cào về (chưa bóc tách email, chưa format).
        + `1ENR`: Đã quét và làm giàu Email đầy đủ qua website/mạng xã hội.
        + `2COL`: File chuẩn Cold Mail 20 cột, đẩy 100% email lên đầu, nháy đơn `'` SĐT, sẵn sàng gửi ngay!
11. **So Khớp Tên Doanh Nghiệp Thông Minh & Nghiêm Ngặt (Smart & Strict Name Matching)**:
    - Khi làm giàu dữ liệu qua Google Maps hoặc danh bạ, **BẮT BUỘC** áp dụng chuẩn hóa:
      * **Khử dấu Unicode NFKD bản địa đa quốc gia**: Đưa `ė` $\rightarrow$ `e`, `ų` $\rightarrow$ `u`, `š` $\rightarrow$ `s`, `ž` $\rightarrow$ `z`, `á` $\rightarrow$ `a`, `ä` $\rightarrow$ `a`, `ö` $\rightarrow$ `o`, `ü` $\rightarrow$ `u`, `ł` $\rightarrow$ `l`, `ą` $\rightarrow$ `a`... để khớp hoàn toàn với tên địa điểm ASCII không dấu trên Google Maps.
      * **Làm sạch triệt để dấu câu sau loại hình**: Khi loại bỏ legal forms (`UAB`, `MB`, `s.r.o.`, `a.s.`, `GmbH`...), cắt sạch dấu phẩy `,`, dấu chấm `.`, gạch nối ở đầu/cuối chuỗi để tránh lệch chuỗi so khớp.
      * **Tách phần dịch tiếng Anh tự động trong ngoặc**: Tự động bóc tách phần chú thích/dịch tiếng Anh mà Google Maps tự chèn vào tên trong ngoặc `(...)` hoặc `[...]` (ví dụ `(Meat menu)`, `(Bakery)`...).
12. **Danh Sách Đen Doanh Nghiệp Cố Định (Permanent Company Blacklist / Hard Exclusion)**:
    - **TUYỆT ĐỐI KHÔNG thu thập hoặc lưu thông tin** của các doanh nghiệp sau trong **mọi bộ cào hiện tại và tương lai** (ở mọi khâu: cào thô, làm giàu Maps, bóc tách email và xuất file Cold Mail):
      * `Scandi Standard Baltics` (bao gồm `Scandi Standard`, `Scandi Standart`, `Scandi -Standard Baltics`, `Scandi Standard - Baltics, UAB`...)
      * `Biliarta` (bao gồm `Biliarta, UAB`, `UAB Biliarta`, `UAB “Biliarta”`...)
      * `Daigre` / `Daigrė` (bao gồm `Daigre, UAB`, `Daigrė, UAB`, `UAB Daigre`...)
    - **Cơ chế triển khai bắt buộc trong mã nguồn**:
      ```python
      PERMANENT_BLACKLIST_COMPANIES = [
          'scandi standard', 'scandi-standard', 'scandi standart',
          'biliarta',
          'daigre', 'daigre'
      ]
      def is_blacklisted_company(name):
          if not name: return False
          n = unicodedata.normalize('NFKD', str(name)).lower()
          n_clean = ''.join(c for c in n if not unicodedata.combining(c))
          return any(b in n_clean for b in ['scandi standard', 'scandi-standard', 'scandi standart', 'biliarta', 'daigre'])
      ```
    - Mọi script đọc dữ liệu, làm giàu Google Maps (`enrich_maps_*.py`) và chuẩn hóa đầu ra (`consolidate_*.py`, format Cold Mail) **BẮT BUỘC** loại trừ tự động các công ty này ra khỏi danh sách kết nối.
13. **KHÔNG Tự Ý Sinh File Phụ `ONLY_EMAILS_READY` / `READY` / `GUESSED_ONLY` Khi Không Được Yêu Cầu**:
    - Mặc định mọi quy trình cào / làm giàu / format / đoán mail **CHỈ xuất tệp chính `[CC]_[IND4]_[SRC4]_2COL.csv`** ở thư mục gốc (cùng bản lưu `0RAW` / `1ENR` trong thư mục lưu trữ `archive/` hoặc `csdl_mlt/`).
    - **TUYỆT ĐỐI KHÔNG tự ý sinh thêm** các file phụ tách riêng dạng `*_ONLY_EMAILS_READY.csv`, `*_READY*.csv`, `*_GUESSED_ONLY.csv`, `*_SEND*.csv` nếu người dùng không yêu cầu trực tiếp trong prompt (trong script Python chỉ cho phép tạo khi truyền cờ tùy chọn như `--export-ready`).

