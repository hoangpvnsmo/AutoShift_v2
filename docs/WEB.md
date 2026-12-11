# AutoShift Web v1

## Chạy ứng dụng

Tại thư mục dự án, dùng Python 3.12+ và Node.js 22.18+:

```powershell
python setup_web.py
python run_web.py
```

Nếu dùng máy mới, cài Git, Python và Node.js trước, mở lại Terminal rồi chạy:

```powershell
git clone https://github.com/hoangpvnsmo/AutoShift_v2.git
cd AutoShift_v2
python setup_web.py
python run_web.py
```

Git không chứa `frontend/dist`, `frontend/node_modules` hoặc CSDL đang dùng.
`setup_web.py` cài thư viện Python, chạy `npm ci` và build giao diện. Nếu mở
trang chủ mà thấy `404 Not Found` nhưng `/api/health` trả `status: ok`, bản cũ
đang thiếu giao diện đã build: dừng server, chạy `python setup_web.py`, rồi chạy
lại `python run_web.py`. Bản mới hiển thị hướng dẫn cài đặt thay cho lỗi 404.

Sau `git pull`, chạy `python setup_web.py --build-only` và khởi động lại server.
Nếu bản cập nhật thay đổi thư viện Python thì chạy đầy đủ `python setup_web.py`.

Mở **http://127.0.0.1:8000**, tạo tài khoản quản lý ở lần đầu. Sau đó có thể
bấm `start_web.cmd` để chạy. Bản frontend đã build không cần Node khi vận hành;
chỉ cần Node khi cài đặt hoặc sửa/build giao diện.

Nếu bấm chạy lần nữa trong khi AutoShift đã mở, chương trình in địa chỉ đang
chạy rồi thoát bình thường. Mở địa chỉ đó để sử dụng; không cần chạy thêm server.
Muốn khởi động lại sau khi sửa Python: dừng cửa sổ server cũ bằng Ctrl+C rồi chạy
lại. Không mở hai server cùng một CSDL web.

`setup_web.py` cũng nhận Node portable trong `.tools/`. Không thay Execution Policy
của Windows. Nếu chỉ sửa giao diện: `python setup_web.py --build-only`.

Nếu vừa cài Node nhưng VS Code chưa nhận lệnh `node`, script còn dò trực tiếp
thư mục cài đặt Windows (`Program Files/nodejs` hoặc `LocalAppData/Programs/nodejs`).
Chạy lại `python setup_web.py`; dòng `Using Node.js` cho biết bản Node được dùng.
Nếu vẫn không tìm thấy, kiểm tra đã cài chương trình Node.js trên máy và đóng hẳn
VS Code rồi mở lại để nhận PATH mới.

## Ba loại lịch

| Loại | Ý nghĩa |
|---|---|
| Năm | Kế hoạch annual/balance/replan; giữ base đầu tiên |
| Repair | Bản nháp, công bố tạm, chốt; có thể mở lại và repair tiếp |
| Chính thức | File Excel nhập sau khi thống nhất đổi ca; chỉ hiển thị lịch đi ca |

Mỗi phiên bản tháng lưu **đủ phân ca của tháng đó**. Phiên bản năm chứa 12 ID tháng.
Nội dung tháng không đổi được dùng lại bằng digest. Không lưu chênh lệch từng ô.
Lần chạy chỉ lưu tham chiếu nguồn và kết quả kiểm tra; thông số vận chuyển cho
worker được xóa khi hoàn tất. Dữ liệu nghiệp vụ hiện hành được lưu một lần cho
mỗi năm; chỉ giữ phần thay đổi bối cảnh của phương án chưa áp dụng.

Đăng ký không sửa lịch đang công bố. Chạy thành công không tự công bố. Chốt là
trạng thái của **lịch repair**, không tạo loại lịch thứ tư. Mở lại giữ bản đang
công bố cho đến khi có bản mới. Mỗi lần chốt được lưu vào lịch sử tháng.

Khi phát sinh CT/BKĐ/ĐT: mở lại → đăng ký → repair từ lịch chốt gần nhất →
xem kết quả → công bố/chốt. Lịch chốt là nguồn cho repair tiếp, replan, cân bằng
năm, thống kê công và OT. Khi chưa chốt lần nào thì dùng bản công bố tạm hoặc
kế hoạch năm. Lịch chính thức không tham gia các phép tính này.

Sau khi sếp duyệt và anh em đổi ca bên ngoài: vào **Lịch tháng → Lịch chính thức**,
chọn **Tải lên lịch chính thức**, xem trước rồi áp dụng. Dùng file `.xlsx` xuất từ
web, giữ cột ID và đủ các cột ngày của tháng; ô trống được đọc là OFF. Chỉ kiểm tra
cấu trúc, tháng, ID và mã ca, không kiểm định định biên, quyền ca, nghỉ hay quota.
Giới hạn file 5 MB. Công thức trong vùng phân ca không được dùng làm mã ca;
các dòng check và cột tổng ở ngoài vùng phân ca được bỏ qua khi nhập.

Trang **Lịch trực** mặc định xem lịch chính thức, có lựa chọn chuyển sang lịch
chốt. Khi chưa nhập chính thức, web hiển thị bản chốt/công bố/năm kèm thông báo.
Chọn xem không thay nguồn tính toán. Bảng chính thức không hiển thị cột thống kê.
Nếu bản chốt đổi sau lần nhập, web giữ lịch chính thức và ghi rõ thông báo.

Lịch sử tháng giữ mọi lần chốt/nhập, người nhập, thời điểm, bản chốt nguồn và file
Excel gốc. Có thể xem lại từng bản bằng danh sách **Bản đang xem**; tải Excel chính
thức trả nguyên file đã nhập. Tải file khác lên chỉ chuyển con trỏ chính thức;
không ghi đè bản cũ và không làm phương án repair đang chờ trở thành lỗi thời.

## Kiểm tra trong Excel

File xuất có 5 dòng ngay dưới lịch: Check_ĐĐVPT, Check_gối ca (rule 2),
Tổng số ca 1, 2, 3. Công thức chạy trong Excel khi sửa ca: mỗi ca cần ít nhất
1 ĐĐV phụ trách, ít nhất 1 người đã trực ca bất kỳ ngày trước, và đủ 3 người.
Đủ hiển thị xanh, thiếu hiển thị đỏ. Nếu chưa có lịch ngày trước tháng để kiểm
tra ngày 1, ô gối ca ghi “Chưa có lịch” màu vàng. Sheet ẩn “Quy tắc Excel”
lưu vai trò và lịch ngày trước tại thời điểm xuất. Các kiểm tra này chỉ nằm
trong file, không cập nhật CSDL hay thay đổi quy tắc của bộ giải.

## Dữ liệu và quyền

- Web dùng **`data/web/autoshift.sqlite3`**, tách khỏi CSDL đầu vào của lõi.
- Khi DATABASE=None, lần đầu nhập một annual JSON đầy đủ, hợp lệ có sẵn trong `settings.DATA`.
  File nguồn được giữ nguyên. Khi khai báo `settings.DATABASE`, luôn ưu tiên CSDL
  đầu vào thật. Khi không có nguồn nào, dùng **demo 2027**, ghi nhãn rõ trên web.
- Tạo năm thật cần DATABASE đã có nhân sự, định biên, giờ ca, quota và lịch sử biên.
- Tài khoản: quản lý, nhân viên liên kết ID nhân sự, chỉ xem. Quyền ứng dụng tách
  với SHIFT/ADMIN. Mật khẩu băm PBKDF2; cookie phiên HttpOnly, SameSite; API ghi
  yêu cầu CSRF. Không có mật khẩu mặc định.
- Web mặc định chỉ nghe localhost. V1 chạy **một tiến trình Uvicorn và một solver
  cùng lúc**. Dùng máy chủ nội bộ/HTTPS nếu triển khai cho nhiều máy; bật
  `AUTOSHIFT_COOKIE_SECURE=1` sau khi có HTTPS. Không công khai trực tiếp bản localhost.

Biến môi trường `AUTOSHIFT_WEB_DATABASE` đổi nơi lưu CSDL web. Sao lưu bằng
SQLite backup khi đang chạy, hoặc dừng ứng dụng rồi sao chép CSDL. Không chỉ sao
chép file chính trong lúc WAL còn đang ghi. Xóa năm yêu cầu gõ `XOA <năm>`;
xóa lịch, đăng ký, thay đổi nhân sự chờ và task của năm, giữ cấu hình/nhân sự
  hiện hành và nhật ký chạy. Lịch sử tháng và file chính thức của năm cũng bị xóa.
  Chỉ dùng khi chắc chắn muốn xóa.

## Sửa ở đâu?

| Muốn sửa | File |
|---|---|
| Màu, kích thước, bố cục | `frontend/src/style.css` |
| Menu, khung ứng dụng | `frontend/src/App.vue` |
| Một màn hình | `frontend/src/views/*View.vue` |
| Ô lịch, chia đôi trước/sau | `frontend/src/components/ScheduleGrid.vue` |
| Tên mã, trạng thái, điều hướng | `frontend/src/state.ts` |
| Hợp đồng API TypeScript | `frontend/src/types.ts` |
| HTTP, kiểm tra quyền | `autoshift_web/api.py` |
| Lưu/công bố/chốt/mở lại/đổi ca | `autoshift_web/service.py` |
| Đọc Excel chính thức, lưu file và lịch sử nhập | `autoshift_web/official.py` |
| Nhân sự, lễ, task ngoài giờ | `autoshift_web/catalog.py` |
| SQL, đọc/ghi phiên bản | `autoshift_web/schema.sql`, `store.py` |
| Chạy CP-SAT ở tiến trình riêng | `autoshift_web/jobs.py`, `worker.py` |
| Thông số và danh mục mục tiêu web | `autoshift_web/config.py` |
| Màu, cột của Excel | `autoshift_web/export.py` |
| Thuật toán, rule cứng, validator | `autoshift/` như trước |

FastAPI chỉ gọi các dịch vụ Python. `autoshift/` không import web hay frontend.
Các lệnh `python run_annual.py`, `run_repair.py`, `run_year_balance.py`,
`run_replan.py` tiếp tục hoạt động với `settings.py` như trước; không cần Node,
FastAPI hay web đang mở. Thay đổi trên web không tự viết lại `settings.py`.

Các runner CLI vẫn xuất JSON/HTML riêng, chưa tự công bố kết quả vào CSDL web.
Mỗi lần chạy từ web gọi trực tiếp workflow Python chung, kiểm định lại rồi lưu
phương án. Nếu muốn đưa kết quả CLI mới vào web sau lần khởi tạo, cần bổ sung
luồng nhập có kiểm định; không chép đè CSDL web.

## Giới hạn nghiệp vụ cần biết

- Lõi hỗ trợ thay đổi vai trò/nhân sự **đầu tháng**; web lưu các thay đổi chờ
  rồi dùng Replan. Ngừng tham gia giữ lịch sử người đó.
- Sau khi áp dụng Replan, Cân bằng năm dùng đúng nhân sự theo ngày hiệu lực,
  kể cả người mới tham gia giữa năm. Người mới chỉ có công chuẩn và phần chia
  công/đêm từ khi tham gia; lịch sử trước tháng bắt đầu cân được giữ nguyên.
  Nếu còn thay đổi nhân sự đang chờ, phải Replan và áp dụng trước khi cân năm.
- Ngày hỗ trợ ADMIN theo lịch hiệu lực và quyền thường/lễ của lõi; chưa có
  cấu hình tùy ý từng thứ trong tuần cho riêng một người.
- Sửa lễ và quy tắc bị từ chối nếu làm lịch đang dùng không hợp lệ. Giờ ca,
  định biên, quota chi tiết lấy từ CSDL đầu vào, chưa có trình biên tập trên web.
- Mục tiêu mới trên web phải có trong registry Python. Công thức mới cần
  thêm compiler, scorer và kiểm thử ở lõi trước.
- “Lịch chính thức” là lịch anh em đi ca; chưa thay thế hệ thống chấm công.
- Khi xem lịch cũ khác cơ cấu nhân sự hiện tại, web giữ ô lịch và báo không
  tính lại thống kê theo cơ cấu mới. Không lưu toàn bộ bối cảnh cho từng bản lịch.
- Annual/balance/replan tạo phương án chờ áp dụng. Không ghi đè các tháng
  vận hành đã công bố; chọn phạm vi tương lai phù hợp.

## Phát triển và kiểm thử

```powershell
python -m pip install -r requirements-web-dev.txt
python -m pytest -q
python run_web.py
# Terminal thứ hai, dùng npm.cmd trên Windows:
cd frontend
npm.cmd ci
npm.cmd run dev
```

Mở URL Vite in ra; `/api` được proxy sang 8000. Build kiểm tra TypeScript trước
khi đóng gói. Có thể định dạng frontend bằng `npm.cmd exec prettier -- --write src`.
Sau khi sửa Python, khởi động lại `run_web.py`. Không cần sửa worker để đổi HTML/CSS.

Kiểm tra YEAR BALANCE nối tiếp REPLAN trên một annual JSON hợp lệ, không ghi
vào CSDL web đang dùng:

```powershell
python tests/run_year_balance_scenarios.py --source path/to/annual_seed.json --output data/validation/year_balance
python tests/run_year_balance_web_scenario.py --source path/to/annual_seed.json --replan data/validation/year_balance/replan_add.json --output data/validation/year_balance_web
```

Lệnh đầu giải và đối soát lịch sử/công/đêm/OT qua tám trường hợp; lệnh sau dùng
CSDL thử riêng để kiểm tra áp dụng REPLAN, worker YEAR BALANCE và áp dụng phương
án. Nguồn kiểm tra là lịch năm 2027 chưa có ID 22/23. Trạng thái
`RESIDUAL_REMAINS` vẫn là lịch hợp lệ nhưng còn mục tiêu mềm chưa đạt; không
đồng nghĩa đã cân hết mọi chỉ tiêu.
