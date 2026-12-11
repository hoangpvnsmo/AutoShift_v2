# AutoShift 8.5

**Giao diện web v1:** chạy `python setup_web.py`, sau đó `python run_web.py` và mở
http://127.0.0.1:8000. Hướng dẫn sử dụng và vị trí sửa code: [docs/WEB.md](docs/WEB.md).
Các runner Python bên dưới vẫn chạy độc lập như trước.

Trên máy mới, cài Python 3.12+, Node.js 22.18+ và Git, mở lại Terminal rồi chạy:

```powershell
git clone https://github.com/hoangpvnsmo/AutoShift_v2.git
cd AutoShift_v2
python setup_web.py
python run_web.py
```

`frontend/dist` và `node_modules` không nằm trên Git. Cần chạy `setup_web.py`
trước lần mở web đầu tiên; nếu thiếu giao diện, trang chủ sẽ hướng dẫn thiết lập.
Sau khi cập nhật code bằng `git pull`, chạy `python setup_web.py --build-only`
và khởi động lại server để dùng giao diện mới.

CSDL lịch và tài khoản không đi kèm Git. Máy mới tạo dữ liệu riêng; muốn dùng
tiếp dữ liệu cũ, chuyển bản sao SQLite theo [hướng dẫn](docs/WEB.md).

Bản độc lập, kế thừa rule cứng và phần quản lý dữ liệu của 8.4.11; thay bộ mục tiêu bằng tên thống nhất và dùng chung phép tính. Giải nén vào **thư mục mới**, không chép đè vào thư mục 8.4 để tránh còn các file cũ.

## Chạy nhanh

Đã kiểm thử với Python 3.12 và OR-Tools 9.15.6755. Trong terminal tại thư mục này:

```powershell
python -m pip install -r requirements.txt
python run_annual.py
```

Hoặc mở file runner trong VS Code và bấm Run Python File. Mỗi lần chạy sinh thư mục riêng trong `data`; không tự ghi lịch, phê duyệt hoặc xóa dữ liệu nguồn.

**Hai nơi cần chỉnh:**

- `settings.py`: nhân sự, đầu vào, tháng, thời điểm, thời gian giải và OT công việc ngoài giờ.
- `autoshift/workflows/objective_policy.py`: thứ tự các mục tiêu. Đổi vị trí trong đúng `*_ORDER`, lưu file rồi chạy lại runner.

`DATABASE=None` là **dữ liệu giả lập 2027**, ca 8 giờ và lịch sử giả lập. Đặt đường dẫn SQLite đã chuẩn bị để dùng dữ liệu thật; dữ liệu thật phải có giờ ca và lịch sử biên hợp lệ. Chương trình không tự lấy giờ ca giả lập thay cho dữ liệu thật.

## Các chức năng

| Chạy | Mục đích | JSON đầu ra |
|---|---|---|
| `run_fresh.py` | Lập một tháng mới | `fresh.json` |
| `run_annual.py` | Lập đủ năm, lũy kế công/đêm qua các tháng | `annual_seed.json` |
| `run_year_balance.py` | Cân phần tương lai của lịch năm có sẵn | `year_balanced.json` |
| `run_replan.py` | Điều chỉnh phần tương lai khi thêm người/chuyển vai trò | `replan.json` |
| `run_repair.py` | Sửa một tháng theo ĐT/CT/BKĐ/OFF | `repair.json` |
| `run_tet_repair.py` | Cân riêng ngày lõi của tháng được chọn | `tet_repair.json` |

Mỗi JSON có một HTML cùng tên. HTML có tổng công, chuẩn, OT ca, OT ngoài, Q, lệch chuẩn, ca đêm/mục tiêu, thống kê lễ và lịch trước/sau trên cùng một ô. Ô trước ở trên, sau ở dưới; tổng công/đêm/sáng/chiều nằm bên phải lịch tháng.

Tháng 4 và tháng 5 được giải cùng khối vì đợt lễ 30/4–3/5 qua biên tháng. **Không bỏ tháng 5.** Lỗi hoặc thiếu tầng của một tháng sẽ không được xuất thành lịch năm hoàn chỉnh.

## Nhân sự và OT

Đổi `SHIFT_COUNT=13` thành `16` để chạy demo 16 SHIFT. ID 1–6 là người phụ trách trong demo. ADMIN 17–19 hỗ trợ ngày thường; ADMIN 20–21 hỗ trợ ngày thường trong tháng 4–5. Cả năm người có quyền hỗ trợ lễ độc lập với quyền ngày thường.

Trong `REPLAN['changes']`, người mới phải có quyền ca rõ ràng:

```python
{
    "employee_id": 22,
    "name": "New",
    "role": "SHIFT",
    "leader": False,
    "can_night": True,
    "can_morning": True,
    "can_afternoon": True,
}
```

Chuyển người cũ sang ADMIN:

```python
{
    "employee_id": 13,
    "role": "ADMIN",
    "leader": False,
    "admin_support": True,
    "admin_holiday_support": True,
}
```

Các thay đổi nhân sự có hiệu lực đầu tháng. Chuyển vai trò giữa tháng cần chính sách công chuẩn riêng, nên chưa tự chia tỷ lệ công chuẩn.

OT công việc ngoài giờ nhập vào `external_tasks` của luồng đang chạy:

```python
external_tasks = [
    {"key": "job-001", "employee_id": 1, "day": "2027-06-30", "hours": 120}
]
```

`key` ổn định để tránh cộng lại cùng công việc khi tiếp tục từ snapshot đã có nhiệm vụ đó. Cùng key nhưng khác nội dung sẽ bị từ chối. Nhiệm vụ được lưu trong snapshot đầu ra, nên REPLAN/REPAIR đọc tiếp vẫn có OT này. Đây là khai báo tường minh; không phải số liệu chương trình tự xác nhận.

Demo không còn ngoại lệ ID 5 được 20 công tháng 3. Công chuẩn cá nhân vẫn có thể khai báo riêng trong SQLite nếu có quyết định nghiệp vụ.

## Chọn lịch nguồn

`snapshot_path=None` chọn `annual_seed.json` mới nhất trong `data/annual_runs`. Đường dẫn nguồn được in trước khi chạy. Để REPLAN tiếp tục từ YEAR BALANCE, đặt đường dẫn chính xác:

```python
REPLAN["snapshot_path"] = (
    r"C:\AutoShift85\data\year_balance_runs\...\year_balanced.json"
)
```

Tương tự cho REPAIR và repair Tết. Không tự chọn nhầm một kết quả REPLAN khác. Loader đọc được snapshot hoàn chỉnh của bản cũ khi lịch vẫn qua Validator; không nhận HTML, lịch thiếu ngày hoặc kết quả thất bại. Kết quả FRESH một tháng không dùng làm đầu vào cho luồng yêu cầu lịch đủ năm.

## Repair thường và repair Tết

REPAIR yêu cầu `as_of` có múi giờ. Ví dụ chạy mô phỏng tháng 8:

```python
REPAIR["month"] = "2027-08"
REPAIR["as_of"] = "2027-07-20T09:00:00+07:00"
REPAIR["changes"] = [
    {"day": "2027-08-10", "employee_id": 9, "code": "BKD"},
    {"day": "2027-08-11", "employee_id": 7, "code": "DT"},
]
```

Thời gian đã qua, các ô khóa và tháng ngoài phạm vi được bảo vệ. BKĐ không giảm công chuẩn hay quyền được chia công; ĐT/CT có công cơ bản. Repair thường tìm phương án hợp lệ ít sửa ở bước A, rồi tối ưu bước B trong giới hạn N + 0/1/2 ô bổ sung, tính từ lịch gốc. Nếu ngân sách không đủ để cân, báo cáo ghi còn lệch.

Repair Tết:

```python
TET_REPAIR["month"] = "2027-02"
TET_REPAIR["as_of"] = "2027-01-20T09:00:00+07:00"
TET_REPAIR["core_days"] = ["2027-02-04", "2027-02-05", "2027-02-06", "2027-02-07"]
```

Các ngày lõi phải thuộc tháng được chọn và đã được khai báo là lễ. Trong lõi chia đều theo khả năng tham gia của SHIFT + ADMIN, không có ưu tiên phần dư cho riêng SHIFT. Ngoài lõi vẫn áp dụng lễ bình thường: chia phần nguyên đều, phần dư ưu tiên SHIFT. Đây là ngoại lệ được khai báo riêng, không sửa lịch lễ mặc định.

Repair thường và Tết mặc định giữ tổng công cơ bản SHIFT không vượt ngân sách của lịch hợp lệ trước bước tối ưu (`preserve_work_budget=True`).

Repair Tết chỉ mở tháng được chọn. Mặc định không áp trần N+2 vì yêu cầu mới có thể cần nhiều ô đổi; dùng `max_edits` nếu muốn giới hạn. Các rule cứng, giờ đã qua, quota ADMIN và ô khóa vẫn giữ nguyên.

## Kiểm thử và bàn giao

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest -q
```

Đọc `docs/OBJECTIVES.md` để hiểu công thức, `docs/ARCHITECTURE.md` để sửa/nâng cấp, và `docs/VALIDATION.md` để xem kết quả chạy thực tế của bản giao. FEASIBLE không chứng minh đã tối ưu; báo cáo giữ điểm còn lệch và các tầng chưa thực hiện.
