# Kiểm thử bản giao 8.5

## Phạm vi dữ liệu

Dữ liệu giả lập 2027: 13 SHIFT, 5 ADMIN (17–21), 9 vị trí/ngày; 23 ngày thuộc 7 đợt lễ đã cấu hình. ADMIN 17–19 hỗ trợ ngày thường cả năm, 20–21 hỗ trợ ngày thường tháng 4–5; quyền lễ độc lập. Ca 8 giờ và lịch sử tháng 12/2026 là dữ liệu giả lập. Công chuẩn chung năm là 248, không còn ngoại lệ ID 5 tháng 3.

Q = công cơ bản + (45 phút/đêm + 30 phút/sáng + 30 phút/chiều + OT ngoài đã khai)/480. Các số dưới là **công quy đổi**, không đồng nghĩa số ca. Không dùng chung số đêm năm để so người mới chỉ tham gia nửa năm với người tham gia đủ năm.

Môi trường: Python 3.12.16, OR-Tools 9.15.6755, pytest 9.2.0. **123 tests passed**, lint F821/F822/F823/F841/F401 và compileall đạt. Có một cảnh báo từ plugin pytest anyio cài sẵn trong môi trường, không có test thất bại.

## Chuỗi chạy và kết quả

ANNUAL → YEAR BALANCE → hai nhánh REPLAN. Repair thường tiếp tục từ nhánh thêm người; repair Tết là nhánh riêng từ ANNUAL gốc.

| Bài chạy | Thời gian thực tế | Rule cứng | Lễ | Đêm | Ô đổi / người ảnh hưởng |
|---|---:|---|---|---|---|
| ANNUAL | 635,17 giây | PASS, đủ 365 ngày/12 tháng | Điểm lệch 0 | 83–84/người cả năm | Lập mới |
| YEAR BALANCE từ tháng 7 | 221,47 giây | PASS | Giữ nguyên tất cả ô lễ, điểm 0 | 83–84, band năm/tháng 0 | 383/16; 11,56% phần tương lai |
| REPLAN thêm ID 22 từ tháng 7 | 286,64 giây | PASS | 4 ô lễ đổi, điểm 0 | Người mới 39; người cũ 80–81; band năm/tháng 0 | 528/18; 15,10% |
| REPLAN ID 13 sang ADMIN tháng 7 | 485,37 giây | PASS | 6 ô lễ đổi, điểm 0 | 12 SHIFT còn lại 86–87; band năm 0, tháng còn 158/156 lượt lệch ngoài biên cộng dồn | 430/16; 12,98% |
| Repair DT/CT/BKD tháng 8 | 36,72 giây | PASS | Không đổi lễ | Band tháng 0 | 8/5; 1,36% tháng 8 |
| Repair lõi Tết 4–7/2 | 87,43 giây | PASS | 18 người, đúng 2 ca lõi/người; ngoài lõi điểm 0 | Band đêm tháng 0 | 21/10; 4,17% tháng 2 |

Mẫu số ô tương lai: YEAR BALANCE 3312; thêm người 3496, gồm hàng người mới; chuyển vai trò 3312. Mẫu số repair tháng 8 là 589, Tết là 504. Khi người mới không có mặt ở lịch gốc, OFF→OFF không tính là thay đổi. Repair thường bỏ riêng ô yêu cầu BKD: còn 7/588 = 1,19%.

## Công/OT và phần còn lệch

ANNUAL có 235–236 công cơ bản, Q vượt chuẩn 4,219–5,375/người; tổng dư 62,063 công. Kế hoạch giảm 1 công/tháng chưa bảo đảm Q bằng chuẩn, vì OT thực tế của 235–236 ca tương đương khoảng 17 công/năm. Đây là kết quả còn dư được công khai, không phải đã cân hết từ ANNUAL.

Trước YEAR BALANCE, khai thêm 393 giờ ngoài ca (49,125 công), đúng một lần, ngày 30/6 cho ID 1/3/5/7/9. Tổng dư baseline lúc này là 111,188 công. Sau cân còn **3,875 công dư trong toàn nhóm**, từng người +0,031–+1,031; MONTH_EXCESS = 0, WORK_YEAR band = 0. WORK_MONTH còn 382/13 = 29,385 công lệch ngoài biên cộng dồn qua người/tháng; đây là cân với mục tiêu tham gia, khác với vượt chuẩn pháp định/cá nhân. Không gọi kết quả này là cân tháng hoàn toàn.

REPLAN thêm người: tổng phần dư dương của SHIFT 10,094 công; riêng ID 22 thiếu 2,469 so chuẩn 6 tháng 128 công. Công cơ bản của ID 22 là 117, OT ca 8,531, Q = 125,531. Người mới không bị dồn đêm và tháng 12 không bị tụt số ca: mỗi tháng 19–20 ca. WORK_YEAR/WORK_MONTH vẫn còn lệch; EXCESS đứng trước WORK và chỉ phạt phần vượt, không tự buộc bù mọi phần thiếu.

| Tháng của ID 22 | Công cơ bản | Đêm | Sáng | Chiều | Q | Chuẩn | Q − chuẩn |
|---|---:|---:|---:|---:|---:|---:|---:|
| 7 | 20 | 7 | 7 | 6 | 21,469 | 21 | +0,469 |
| 8 | 19 | 7 | 7 | 5 | 20,406 | 22 | −1,594 |
| 9 | 19 | 6 | 7 | 6 | 20,375 | 20 | +0,375 |
| 10 | 20 | 7 | 10 | 3 | 21,469 | 21 | +0,469 |
| 11 | 19 | 6 | 8 | 5 | 20,375 | 21 | −0,625 |
| 12 | 20 | 6 | 8 | 6 | 21,438 | 23 | −1,563 |

MIX không nằm trong ORDER mặc định, nên sáng/chiều của người mới còn chênh. Có thể thêm MIX_MONTH trước STABILITY nếu muốn cân tỷ lệ hai ca này, với đánh đổi về mục tiêu đứng sau.

REPLAN chuyển vai trò: 12 SHIFT còn lại dư dương tổng 22,156 công, phạm vi +0,156–+5,531/người; tháng không vượt cơ bản nhưng còn lệch WORK và một phần NIGHT_MONTH. ID 13 đã sang ADMIN phải đủ đúng công chuẩn cơ bản từng tháng ADMIN; Q năm của ID 13 còn +2,406 do OT lịch sử, không nằm trong EXCESS của nhóm SHIFT còn lại. Cân đêm/lễ được ưu tiên trước giảm công nên chưa thể gọi phần công là tối ưu cuối cùng.

Repair thường giữ công chuẩn và tổng công SHIFT 270, không giảm quota vì BKD. Bước A cần 6 ô, bước B dùng tối đa 8; còn điểm WORK_MONTH 29/14. Repair Tết giữ tổng công SHIFT tháng 2 ở 201, không tăng hàng chục ca để giảm ADMIN; ADMIN hỗ trợ thường vẫn 36 ca. TARGET_MET của Tết chỉ áp dụng các mục tiêu đã chọn cho tháng đó, không xác nhận cả năm đã hết dư. Nó chạy từ ANNUAL gốc nên dư cả năm vẫn tương tự ANNUAL.

## Vì sao sửa khởi tạo REPLAN

Baseline cũ trong lần thử có thể ưu tiên phân bổ nguồn lực trước lễ. Khi giải lễ lại sau đó, hint cân đêm của người mới bị loại và ca đêm bị dồn lệch. Bản giao tối ưu lễ ngay trong structural baseline khi HOLIDAY_FAIR đứng đầu ORDER; các bước gợi ý giữ tạm ô lễ trên bản sao, bảo vệ mức đêm/EXCESS đã đạt khi thử kết hợp. Mô hình chính không bị khóa theo slot ADMIN của seed và không có nhánh chỉ dành cho người mới.

## Các hậu kiểm đã đạt

- Tất cả sáu lịch đủ năm được Validator độc lập chấp nhận; tháng 5 có đủ.
- Quá khứ trước tháng 7 không đổi trong YEAR BALANCE/REPLAN; tháng ngoài phạm vi không đổi trong hai repair.
- ADMIN đủ đúng công cơ bản chuẩn từng tháng; không ca đêm/cuối tuần ngoài lễ; có thể đi đêm lễ.
- 393 giờ nhiệm vụ giữ nguyên qua YEAR BALANCE → REPLAN → repair, không cộng lặp.
- Số ô đổi trong điểm solver khớp audit lịch gốc; các mục tiêu cuối không vượt điểm đã bảo vệ ở tầng tương ứng.
- Lõi Tết 36 vị trí/18 người được chia 2/người; ngày lễ ngoài lõi theo công thức thông thường.
- Seed ANNUAL gốc giữ nguyên byte, SHA-256 ghi trong final_audit.json của gói kết quả.

Biên tháng 1 đã dùng lịch sử giả lập. Chưa có lịch tháng 1/2028, nên nối ca sang năm sau phải kiểm tra khi tạo năm tiếp theo. Các bài này kiểm tra thuật toán trên dữ liệu mô phỏng, không thay việc hậu kiểm dữ liệu thật.

## Chạy lại

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest -q
python tests/run_scenarios.py --source "C:\AutoShift85Results\annual\annual_seed.json"
```

Bỏ --source để lập lại cả năm. Mặc định ANNUAL/YEAR BALANCE 22 giây/tầng; REPLAN 25 giây/tầng, seed 90 giây + OT seed 45 giây; 4 workers. Giới hạn tổng lần lượt 300 giây/khối ANNUAL, 500 giây YEAR BALANCE, 600 giây REPLAN, 180 giây repair, 300 giây Tết. Giải nhiều workers có thể cho lịch và thời gian khác; so các rule/điểm/mức lệch, không đòi JSON mới giống từng byte lịch mẫu.

Hai thử nghiệm bổ sung: FRESH 16 SHIFT tháng 1 cho đêm 5–6 và lễ 0 nhưng còn O01=3 với ngân sách ngắn; đưa ADMIN_USE lên đầu cho ADMIN thường=0 nhưng O01=14. Cả hai hợp lệ và minh họa ORDER thực sự thay đổi đánh đổi.
