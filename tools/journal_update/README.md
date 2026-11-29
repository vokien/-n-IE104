# Module Tự Động Cập Nhật Tạp Chí & Special Issues (Journal Update Pipeline)

Module tự động hóa cập nhật chỉ số học thuật (Scopus Quartile Q1-Q4, CiteScore, SJR, H-index) và cào thông báo **Số đặc biệt (Special Issues / Call-for-Papers)** có hạn nộp bài cụ thể cho danh mục hơn 8,200 tạp chí thuộc dự án ScopusVenue (IE104).

---

## 1. Kiến Trúc Kỹ Thuật

- **Engine thu thập**: Sử dụng framework **Scrapling v0.5.1** với cơ chế giả lập header trình duyệt chuẩn, chống chặn bot và hỗ trợ xử lý luồng mạng bất đồng bộ.
- **Chiến lược Batch Processing**: Gom nhóm 50-100 ISSN trong một truy vấn tới OpenAlex API, giúp cập nhật toàn bộ 8,277 tạp chí chỉ trong 1-2 phút (thay vì quét 8,277 trang đơn lẻ tốn hàng giờ).
- **Trích xuất Special Issues**: Cào các thông báo Call-for-Papers số đặc biệt từ các nguồn học thuật uy tín, chuẩn hóa hạn nộp theo múi giờ Anywhere on Earth (AoE - UTC-12), tự động tích hợp vào trường `submission_deadlines` để hiển thị đồng hồ đếm ngược trên `timeline.html` và `venues.html`.
- **Bảo vệ toàn vẹn dữ liệu (Atomic Write)**: Ghi ra file tạm (`tempfile`) và thực hiện hoán đổi nguyên tử (`atomic replace`), đảm bảo file `data/jour.json` không bao giờ bị rỗng hay hỏng dữ liệu khi có sự cố mạng.

---

## 2. Hướng Dẫn Chạy Trên Máy Cục Bộ (Local)

Mở terminal tại thư mục gốc của repository:

```powershell
# 1. Cài đặt các thư viện cần thiết (nếu chưa có)
python -m pip install -r tools/journal_update/requirements.txt

# 2. Chạy toàn bộ bộ test kiểm thử tự động
python -m unittest discover -s tools/journal_update -p "test_*.py" -v

# 3. Chạy thử nghiệm chế độ an toàn (Dry-run, không ghi đè dữ liệu)
python tools/journal_update/refresh.py --limit 100 --dry-run

# 4. Chạy cập nhật thực tế
python tools/journal_update/refresh.py --batch-size 50
```

### Các tùy chọn dòng lệnh (CLI Options):
- `--limit <N>`: Chỉ xử lý N tạp chí đầu tiên (phục vụ kiểm tra nhanh).
- `--batch-size <N>`: Số lượng ISSN gom nhóm trong mỗi request (mặc định: 50).
- `--dry-run`: Chạy toàn bộ pipeline nhưng không ghi đè vào `data/jour.json`.
- `--skip-openalex`: Bỏ qua cập nhật chỉ số, chỉ cào Special Issues.
- `--skip-special-issues`: Bỏ qua Special Issues, chỉ cập nhật chỉ số học thuật.

---

## 3. Vận Hành Tự Động Trên GitHub Actions

Workflow được cấu hình tại `.github/workflows/update-journals.yml`:
- **Tần suất**: Chạy định kỳ vào ngày 1 hàng tháng (hoặc kích hoạt thủ công qua nút **Run workflow** khi có thông báo bảng xếp hạng Scopus mới).
- **Cơ chế**:
  1. Kiểm tra môi trường và chạy toàn bộ unit test (`test_*.py`).
  2. Thực thi cập nhật dữ liệu qua `refresh.py`.
  3. Nếu có thay đổi, tự động tạo Pull Request mới gửi đến nhánh chính với báo cáo chẩn đoán đính kèm.

## Pilot chủ đề đã đăng từ Crossref

Các cụm từ đã duyệt từ tiêu đề bài Crossref giai đoạn 2022–2025 được gộp vào
`scope_keywords` để BM25 đọc như các từ khóa có sẵn. DOI minh chứng và số bài theo từng cụm nằm trong
[`publication_keyword_evidence.json`](publication_keyword_evidence.json).

Chạy các lệnh sau từ gốc repo để tái tạo pilot:

```powershell
python tools/journal_update/publication_keywords.py
python tools/journal_update/publication_keywords.py --mine
python tools/journal_update/publication_keywords.py --publish tools/journal_update/publication_keyword_reviewed.json
```

Lệnh đầu duyệt theo ISSN và năm, lưu mỗi năm tải xong trong `.cache/crossref-publications`.
IEEE Access và Computers and Security dùng toàn bộ năm. Scientific Reports và PLOS One
lấy tối đa 1.000 bản ghi Crossref mỗi tháng 1, 4, 7 và 10 trong từng năm.
Lệnh thứ hai tạo danh sách ứng viên có ít nhất 3 DOI khác nhau qua ít nhất 2 năm.
Lệnh cuối xác minh danh sách đã duyệt với dữ liệu trước khi cập nhật 4 journal và xuất minh chứng.
Số đếm phản ánh tiêu đề Crossref thu được trong khoảng thời gian này.

## Mở rộng ra toàn danh mục

Workflow **Update publication keywords** chạy tạp chí vào **09:25 ngày 1 mỗi tháng**
và hội nghị vào **03:25 mỗi 3 ngày**, theo giờ Việt Nam. Nhánh hội nghị dùng chung mốc
chu kỳ với workflow cập nhật hội nghị. Mỗi lượt theo lịch chỉ quét và cập nhật loại
tương ứng. Có thể chọn `journal`, `conference` hoặc `all` khi bấm **Run workflow**.
Mỗi lượt quét tối đa 220 phút, tiếp tục từ cache và tải lên artifact
`publication-keyword-updates` kèm báo cáo DOI.

Sau khi quét thành công, job `publish` lấy dữ liệu mới nhất của nhánh đang chạy, kiểm tra
lại định danh và bằng chứng rồi gộp từ khóa vào `scope_keywords`. Job tự commit và push
`data/jour.json` và `data/conf.json` nếu có thay đổi, kể cả khi lượt quét còn mục đang chờ.
Job quét chỉ có quyền đọc. Job ghi không chạy cho PR, cần nhánh cho phép bot push trực
tiếp và dùng push thường. Nếu nhánh thay đổi sau khi job lấy dữ liệu, push có thể bị
từ chối. Lượt sau có thể dùng lại cache để áp dụng trên bản mới.

Để chuyển từ máy local sang Actions, xuất checkpoint mới nhất trước khi commit:

```powershell
python tools/journal_update/enrich_publications.py --export-checkpoint tools/journal_update/publication_checkpoint.json.gz
```

Khi file workflow có mặt trên nhánh mặc định, chạy **Run workflow**. Job nhập checkpoint
vào cache và tiếp tục các venue còn thiếu. Sau khi job đầu tiên đã lưu cache, có thể
bỏ file checkpoint khỏi nhánh ở một commit sau.

Mỗi venue được lấy tối đa 500 bản ghi giai đoạn 2022–2025. Journal được đối chiếu bằng
ISSN/eISSN. Conference được đối chiếu bằng tên sự kiện hoặc tên proceedings khi thiếu tên
sự kiện. Mỗi cụm 2–3 từ phải xuất hiện trong ít nhất 3 DOI qua ít nhất 2 năm. Báo cáo
`publication_keyword_report.json` phân biệt các venue đã có dữ liệu, được bổ sung, thiếu
định danh hoặc bằng chứng, đang chờ, và cần thử lại do lỗi mạng. Một lượt quét hết danh mục
có thể vẫn để trống venue thiếu bằng chứng trong mẫu.

Chạy cục bộ để tiếp tục từ cache hoặc xuất báo cáo ngay từ cache hiện tại:

```powershell
python tools/journal_update/enrich_publications.py --max-minutes 220
python tools/journal_update/enrich_publications.py --max-minutes 0 --output .cache/publication-preview
```

Để áp dụng thủ công từ báo cáo sau một lượt chạy cục bộ, dùng lệnh sau.
Lệnh đối chiếu lại định danh, kiểm tra bằng chứng DOI và gộp từ khóa vào
`scope_keywords` mà không tạo từ khóa trùng.

```powershell
python tools/journal_update/enrich_publications.py --apply-report path/to/publication_keyword_report.json
git diff -- data/jour.json data/conf.json
```
