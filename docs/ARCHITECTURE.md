# Cấu trúc và bàn giao 8.5

## Dòng dữ liệu

```mermaid
flowchart TD
    A[SQLite hoặc snapshot] --> B[Context]
    B --> C[Adapter nghiệp vụ]
    P[ORDER và biên] --> C
    C --> D[Biến ngày và rule cứng]
    D --> E[Bộ mục tiêu dùng chung]
    E --> F[Giải tuần tự]
    F --> V[Validator độc lập]
    F --> M[Tính điểm độc lập]
    V --> R[JSON và HTML trước sau]
    M --> R
```

Các adapter khác nhau về dữ liệu và phạm vi, không định nghĩa lại công thức cân đêm/công. ANNUAL cung cấp prefix đã lập; YEAR BALANCE cung cấp lịch sử và kế hoạch OT; REPLAN áp dụng nhân sự theo thời điểm; REPAIR chỉ mở một tháng và khóa theo giờ.

## File cần biết

| Nơi | Trách nhiệm |
|---|---|
| `settings.py` | Tất cả đầu vào của sáu runner |
| `run_*.py` | Mỗi file gọi một chức năng; không chứa thuật toán |
| `autoshift/app.py` | Chọn nguồn, gọi workflow, lưu kết quả và báo cáo |
| `autoshift/snapshots.py` | Đọc/ghi JSON, khôi phục ID số, kiểm tra lịch nguồn, OT có key chống trùng |
| `context.py` | Gom dữ liệu SQLite thành dữ liệu đầu vào thống nhất |
| `storage/` | Schema, repository, import lịch lễ; không tối ưu |
| `rules/definitions.py` | Mã ca, giờ ca, quyền SHIFT/ADMIN |
| `rules/admin_policy.py` | ADMIN ngày thường/ngày lễ và quota tháng |
| `rules/validator.py` | Kiểm tra độc lập đủ người, phụ trách, nối ca, chuỗi ca, nghỉ, quyền và khóa |
| `workflows/objective_policy.py` | ORDER chính; không có công thức điểm |
| `solver/objective_registry.py` | Danh mục tên, yêu cầu đầu vào, mở rộng STABILITY |
| `solver/constraints.py` | Dựng biến ngày và các rule cứng từ Context |
| `solver/participation_fairness.py` | Một compiler dùng chung cho WORK/NIGHT/MIX theo tháng/năm |
| `metrics/participation.py` | Quyền tham gia theo ngày, mục tiêu và tính điểm năm độc lập |
| `metrics/participation_monthly.py` | Mục tiêu tháng, điều chỉnh lịch sử người tiếp tục làm SHIFT, điểm độc lập |
| `solver/projection.py` | Ghép các mục tiêu sống cho FRESH/ANNUAL/REPAIR |
| `solver/excess.py`, `metrics/excess.py` | Một công thức EXCESS, hai phía dựng mô hình và tính độc lập |
| `solver/annual_ot_gate.py`, `metrics/annual_ot_gate.py` | Giới hạn giảm công theo phần vượt chuẩn năm; không tự duyệt nghỉ |
| `solver/year_allocation.py`, `metrics/year_forecast.py` | OT tương lai, kế hoạch phân bổ và bảo toàn số dư |
| `solver/admin_objectives.py`, `metrics/admin_support.py` | Cân ADMIN và phân bố thay đổi |
| `solver/holiday.py`, `metrics/holiday.py` | Chính sách lễ bình thường và phần lõi Tết được khai báo |
| `solver/engine.py` | Bộ chạy tuần tự; bảo vệ điểm, timeout, seed và kiểm tra ứng viên |
| `workflows/fresh.py`, `annual.py` | Lập mới tháng và năm; khối lễ qua tháng |
| `workflows/year_balance.py`, `replan.py` | Điều phối phần tương lai, dùng chung compiler, giữ quá khứ |
| `workflows/repair.py`, `repair_inputs.py` | Repair thường/Tết; clock, request, tháng ngoài phạm vi |
| `workflows/*seed*.py`, `*warm_start.py`, `structural_baseline.py` | Tạo hint và baseline OT trung tính; không là ORDER nghiệp vụ mới |
| `reporting/audit.py`, `html.py`, `calendar.py` | Tính lại kết quả, so trước/sau, báo cáo thống nhất |

Các file thuật toán 8.4.2/3/4/5/6 cũ, Year Optimizer/LNS cũ và runner theo số bước đã bỏ khỏi gói. Không cần chạy year_optimized trước: annual_seed hợp lệ dùng trực tiếp được.

## Quy tắc bảo trì

1. Chỉnh ưu tiên: chỉ sửa ORDER, không sửa compiler. Tên trùng hoặc mục tiêu thiếu đầu vào bị báo trước khi giải.
2. Chỉnh độ chặt: sửa band trong settings. Band là mức chấp nhận, không phải hàm FINE riêng.
3. Chỉnh nghiệp vụ cứng: cập nhật cùng lúc compiler constraints và Validator, kèm ca kiểm thử hợp lệ/bất hợp lệ. Không đưa rule cứng vào ORDER.
4. Thêm mục tiêu: định nghĩa nghĩa và đơn vị; viết phép tính độc lập trong metrics; viết biểu thức CP tương ứng; đăng ký tên/yêu cầu đầu vào; đưa vào projection phù hợp; kiểm thử parity trên lịch đã cố định; sau đó mới đưa tên vào ORDER.
5. Đổi compiler: so lại các luồng dùng chung. Tính lại mục tiêu khi tổng SHIFT/ADMIN đổi, không chốt mục tiêu từ một nghiệm tùy ý.
6. Giữ cùng một lịch gốc khi đếm thay đổi. Bước seed không được trở thành mốc mới làm giảm giả số ô đổi.
7. Thay đổi hiệu năng thuần túy phải giữ kết quả kiểm tra độc lập. Không giấu một lỗi kế toán/permission bằng fallback có vẻ thành công.

## Ranh giới cố ý giữ riêng

Phần dựng biến CP và phần tính điểm độc lập không gộp thành một hàm: nếu dùng chính biểu thức CP để hậu kiểm thì có thể tự xác nhận cùng một lỗi.

FRESH/ANNUAL dùng cùng phép tính công/đêm với hai luồng sau, nhưng không có ledger OT năm hoàn chỉnh để dùng EXCESS. Vì vậy O01/OT_PLAN_EXCESS vẫn có ý nghĩa riêng.

Repair thường có bước A để xác định ngân sách ít sửa và bước B dùng ORDER trong ngân sách đó. Repair Tết bỏ trần N+2 mặc định, giữ giới hạn tháng/giờ/ô khóa. Đây là khác biệt nghiệp vụ, không tạo ra một bản sao công thức cân công/đêm.

## Kiểm tra giao bản

- Chạy toàn bộ pytest và kiểm tra import/biên dịch.
- Chạy đủ năm với lễ, rồi tiếp tục từ chính annual_seed đó.
- Kiểm tra hai REPLAN: thêm người và chuyển SHIFT sang ADMIN.
- Kiểm tra repair ĐT/CT/BKĐ và repair Tết có lõi riêng.
- Tính lại công/OT/đêm/lễ/số ô đổi bằng audit độc lập; kiểm tra quá khứ và tháng ngoài phạm vi giữ nguyên.
- Đối chiếu những điểm còn lệch với log và thời gian giải; không chỉ nhìn Validator PASS.

## Khởi tạo REPLAN khi đổi nhân sự

Nếu mục tiêu đầu tiên của ORDER là HOLIDAY_FAIR, structural baseline cân lễ trước khi xác định nguồn lực OT trung tính. Khi đã có điểm lễ bằng 0, các bước gợi ý cân tháng giữ tạm những ô lễ đó trên bản sao mô hình. Nhờ vậy không vứt bỏ một phân bố đêm tốt của người mới chỉ để giải lại lễ ở cuối. Mô hình chính vẫn mở toàn bộ ngày tương lai được phép sửa và chạy đúng ORDER; khóa tạm chỉ phục vụ hint.

Repair tìm nghiệm hợp lệ ở mô hình gọn trước khi dựng các biến cân bằng/phân tán. Bước B giới hạn tổng công cơ bản SHIFT theo ngân sách công của bước A, mặc định `preserve_work_budget=True`. Không giảm quota cá nhân vì BKD và không được dùng việc tăng tổng công SHIFT để tự giảm ADMIN. Lễ qua biên tháng được tính trên cả đợt; chỉ tháng được chọn có biến sửa.

Báo cáo chuẩn hóa ô vắng mặt của người mới/người rời nhóm thành OFF khi đếm thay đổi. Thêm một hàng nhân sự không tự tính tất cả ngày OFF là ô đổi; HOLIDAY_KEEP dùng cùng quy ước.
