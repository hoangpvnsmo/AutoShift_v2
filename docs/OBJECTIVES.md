# Hợp đồng mục tiêu AutoShift 8.5

## Cấu hình và cơ chế chạy

`workflows/objective_policy.py` là nơi duy nhất khai báo thứ tự mục tiêu chính cho từng luồng. Bộ đăng ký ở `solver/objective_registry.py` kiểm tra tên và đầu vào. Tên cũ như E02/E07/FAIR_NIGHT không được nhận như alias.

Các tầng tối ưu tuần tự. Sau mỗi tầng, mức điểm đạt được được bảo vệ; tầng sau có thể cải thiện tầng trước, nhưng không làm xấu mức đã bảo vệ. Hết thời gian giữ nghiệm đã kiểm tra và ghi rõ trạng thái; không gọi FEASIBLE là tối ưu toàn cục. ADMIN allowance mặc định bằng 0; nếu khai báo khác 0 thì dung sai phải hiện trong kết quả.

`STABILITY` là một mục tiêu ghép có ba bước tuần tự công khai trong log: `EDIT_COUNT → EDIT_CLUSTER → EDIT_DAILY`. Không cộng có trọng số ba điểm này.

Mô hình chỉ dựng mục tiêu nâng cao như MIX khi được chọn. FRESH/ANNUAL tìm nghiệm khả thi, có thể dùng mục tiêu cục bộ đầu tiên để hướng dẫn tìm kiếm, rồi tối ưu theo ORDER trên mô hình sống. Không khóa nguồn lực SHIFT/ADMIN theo từng ngày như bản cũ.

## Công và OT

Với SHIFT, toàn bộ các mục tiêu WORK dùng Q:

`Q_minutes = 480 × công cơ bản + 45 × đêm + 30 × sáng + 30 × chiều + OT ngoài đã khai`.

Công cơ bản SHIFT gồm ca 1/2/3, CT, DT; không có công T. BKD/OFF không tạo công. ADMIN có cả T và phải đủ đúng công chuẩn cơ bản tháng, không được trực đêm ngày thường hoặc trực cuối tuần ngoài lễ. ADMIN trực lễ theo quyền hỗ trợ lễ, gồm ca đêm khi được phép.

ANNUAL giữ `O01` để hạn chế vượt công cơ bản và `OT_PLAN_EXCESS` để cố đạt mục tiêu cơ bản `chuẩn − monthly_shift_relief`. Giảm 1 công/tháng là kế hoạch được khai báo, không phải OT được cấp thêm hoặc nghỉ bù được duyệt. OT thực tế của lịch vẫn tính lại theo từng ca trong WORK và báo cáo.

FRESH/ANNUAL cân WORK theo Q sống là thay đổi thực chất so với O03 công cơ bản của bản cũ; không chỉ đổi nhãn. Công chuẩn gốc không bị thay bằng mục tiêu kế hoạch.

## EXCESS dùng chung

Cả YEAR BALANCE và REPLAN gọi cùng `solver/excess.py::compile_excess` và `metrics/excess.py::score_excess`:

```
YEAR_EXCESS  = Σ_i max(0, Q_i − 480 × chuẩn_năm_i)
MONTH_EXCESS = Σ_m,i max(0, 480 × công_cơ_bản_mi + U_mi − 480 × chuẩn_tháng_mi)
EXCESS       = YEAR_EXCESS + MONTH_EXCESS
```

U là tín dụng kế hoạch OT, không phải OT kiếm được hoặc công được cộng thêm vào Q năm. YEAR BALANCE được tối ưu U trong giới hạn nguồn OT, công thực sự được giảm và dư năm; REPLAN dùng mức U được khai báo (`planned_ot_use`, mặc định 0). Công thức EXCESS giống nhau, đầu vào U có cách khai báo khác nhau.

OT tương lai từ ca thay đổi trực tiếp theo biến lịch; ADMIN thay SHIFT thì OT SHIFT giảm ngay trong mô hình. Chỉ phần vượt chuẩn năm của baseline OT trung tính mới mở ngân sách giảm công/huy động ADMIN bổ sung. 250 công + 5 công OT so chuẩn 261 không mở quyền giảm thêm. Nguồn OT tháng hiện tại chỉ dùng từ tháng sau. Không tự quyết toán thiếu công sang năm sau.

OT_CARRY không còn nằm trong ORDER chính. Sau khi chốt lịch ứng viên, YEAR BALANCE đối soát U trên chính lịch cố định, trong các giới hạn đã đạt; bước này không đổi ca hoặc tự duyệt nghỉ bù.

## NIGHT và WORK

Một bộ tính tham gia dùng chung cho bốn luồng. Mục tiêu của người i bằng tổng phần chia trong các ngày người đó thực sự thuộc SHIFT và đủ quyền ca. Tổng đêm SHIFT theo ngày là biến sống; ADMIN nhận đêm lễ thì phần đêm SHIFT được tính lại.

- NIGHT chia theo quyền ca và thời gian tham gia.
- WORK chia nguồn Q theo công chuẩn cá nhân và thời gian tham gia.
- ANNUAL: YEAR là lũy kế đến cuối khối tháng đang lập.
- YEAR BALANCE/REPLAN: YEAR gồm lịch sử cố định và toàn bộ tương lai đang điều chỉnh.
- Người mới vào tháng 7 không có nợ công/đêm trước tháng 7.
- YEAR BALANCE nhận trực tiếp lịch hợp lệ sau REPLAN. Công chuẩn năm chỉ cộng
  các tháng thực sự tham gia; công và OT lịch sử vẫn tính từ ngày hiệu lực đến
  trước tháng bắt đầu cân. Người vào tháng 7, cân từ tháng 10 có lịch sử tháng
  7–9. Mỗi tháng tham gia phải đủ tháng, vai trò không đổi trong tháng và có
  công chuẩn rõ ràng; không tự chia tỷ lệ công chuẩn cho người vào giữa tháng.
- `ANNUAL_SPREAD` trong dự báo là chênh lệch giữa các mức Q trừ công chuẩn cá
  nhân, chỉ để chẩn đoán. Cân công bằng vẫn dùng WORK_YEAR/WORK_MONTH theo phần
  chia tham gia, không ép tổng Q người làm nửa năm bằng người làm đủ năm.
- Mục tiêu tháng của YEAR BALANCE/REPLAN có điều chỉnh lịch sử được phân đều theo thời gian còn lại, chỉ giữa người tiếp tục làm SHIFT. Người mới có điều chỉnh lịch sử bằng 0.
- BKD/CT/DT là ràng buộc vị trí, không loại người đó khỏi mẫu số chia công/đêm.

Điểm band là `Σ max(0, |thực tế − mục tiêu| − biên)`. Biên công tính theo công, biên đêm theo lượt. Biên 0 nghĩa cố sát mục tiêu nhất; do số nguyên, điểm tối thiểu có thể vẫn dương. Biên ±1 quanh mục tiêu không bảo đảm khoảng cao nhất−thấp nhất chỉ bằng 1.

NIGHT_YEAR và NIGHT_MONTH đứng trước EXCESS trong cấu hình mặc định của YEAR BALANCE/REPLAN. Điều này bảo vệ cân đêm trước phần tiết kiệm OT nhỏ. Không còn tầng FINE riêng trong cấu hình chính; muốn siết hơn thì giảm biên.

## Lễ và ADMIN

Lịch lễ dùng nguyên lịch do người vận hành đã chốt, không phân loại nguyên lương/nghỉ bù.

Với một đợt lễ có D lượt ca và N người đủ điều kiện ổn định:

- Phần nguyên `b = D // N`.
- Phần dư `r = D % N` ưu tiên SHIFT, phần còn lại mới đến ADMIN.
- ADMIN tổng mục tiêu `b × số_ADMIN + max(0, r − số_SHIFT)`.
- Mỗi người hướng đến b hoặc b+1 lượt.

Nếu thời gian tham gia khác nhau thì phần nguyên được tính theo số ngày đủ điều kiện trong đợt. Quyền hỗ trợ lễ độc lập quyền hỗ trợ ngày thường. HOLIDAY_FAIR chỉ cân đợt, không bắt cộng đều số lễ toàn năm.

ADMIN_USE và ADMIN_FAIR đều loại ngày lễ. ADMIN_FAIR cộng độ lệch năm và tháng đã chuẩn hóa theo số ngày có khả năng hỗ trợ. Không còn giới hạn ngầm chỉ được đổi người trong các slot ADMIN đã có.

HOLIDAY_KEEP và ANNOUNCED_KEEP là mục tiêu bảo vệ lịch cũ, khác HOLIDAY_FAIR. Muốn ưu tiên bảo vệ thì chèn tên đó vào ORDER; ô khóa và quá khứ vẫn luôn là ràng buộc cứng.

## Repair Tết

TET_CORE_FAIR đứng đầu ORDER riêng của repair Tết. Chỉ xét các ngày lõi được khai báo; chia phần nguyên/phần dư công bằng giữa mọi người đủ điều kiện, không áp ưu tiên phần dư SHIFT trong lõi. Ngoài lõi, HOLIDAY_FAIR dùng lại công thức bình thường trên những ngày lễ còn lại. Không thay quyền ca, quota ADMIN hoặc lịch tháng khác.

## Mục tiêu tùy chọn

MIX_YEAR/MIX_MONTH cân tỷ lệ sáng/chiều so với tỷ lệ nguồn ca, không ép số sáng bằng số chiều. WEEKEND_FAIR cân trực cuối tuần ngoài lễ. REST_ISOLATED giảm OFF lẻ; REST_WEEKEND tăng số cặp thứ Bảy/chủ nhật OFF; ROTATION giảm cửa sổ chỉ một loại ca; PREFERENCES xử lý PREFER/AVOID.

Mục tiêu thiếu đầu vào bị từ chối, không tự đổi ý nghĩa hoặc bỏ qua. EXCESS cần mô hình OT năm nên không chèn trực tiếp vào FRESH/ANNUAL. Các mục tiêu giữ lịch cần lịch tham chiếu; TET_CORE_FAIR cần ngày lõi. ORDER không thể vượt các rule cứng hoặc làm thay đổi thời gian hiệu lực của nhân sự.

## Nghiệm khởi tạo và ORDER

Nghiệm tạo để giảm ADMIN/OT chỉ là hint. Trước khi giải chính, chương trình kiểm tra các hint theo rule, gate OT và giới hạn sửa; chọn theo đúng vector ORDER đang dùng. Không để hint giảm OT nhưng làm xấu lễ thắng một lịch lễ tốt khi lễ đứng trước OT.

REPLAN còn thử kết hợp các ưu tiên đứng trước với mức cân đêm và mức EXCESS đã đạt trên một bản sao mô hình. Cách này giữ phân bố đêm tốt của người mới khi tìm cách chia lại lễ. Các giới hạn tạm của bước thử không đi vào mô hình chính. Nếu không tìm được tổ hợp trong ngân sách, vẫn báo tình trạng và giải theo ORDER trên phạm vi gốc; không biến biên mềm thành rule cứng ngầm.

Repair giữ ngân sách công cơ bản của nhóm SHIFT không vượt lịch hợp lệ ở bước A. Điều này ngăn việc giảm ADMIN bằng cách tự tăng hàng loạt công SHIFT trong tháng, làm hỏng kế hoạch OT của năm. Với Tết không có yêu cầu ĐT/CT mới, ngân sách là tổng công SHIFT của lịch nguồn. Có thể khai báo `preserve_work_budget=False` nếu chủ động muốn mở lại tổng công; mặc định giữ nguyên giới hạn này.

Khi repair một tháng có lễ qua biên tháng, phần chia vẫn tính toàn bộ đợt lễ, gồm các ngày không được sửa của tháng bên cạnh. Chọn đợt trước khi tách ngày lõi, nên phần lễ ngoài lõi nằm ở tháng khác vẫn được đánh giá. Giới hạn tháng sửa không bị nới rộng.

Trạng thái TARGET_MET đánh giá các mục tiêu có ngưỡng/đích 0 thực sự được chọn trong ORDER. MIX và các điểm chẩn đoán không tự làm trạng thái thành RESIDUAL khi không được chọn.

## Danh mục để chỉnh ORDER

| Tên | Ý nghĩa ngắn | Phạm vi |
|---|---|---|
| HOLIDAY_FAIR | Cân từng đợt lễ, dư ưu tiên SHIFT | Các luồng |
| NIGHT_YEAR / NIGHT_MONTH | Phần lệch đêm ngoài biên, theo năm / tháng | YEAR cần phạm vi lũy kế; MONTH dùng mọi luồng |
| WORK_YEAR / WORK_MONTH | Phần lệch Q ngoài biên, theo năm / tháng | Như NIGHT |
| O01 | Tổng công cơ bản vượt chuẩn tháng | Các luồng có tháng đầy đủ |
| OT_PLAN_EXCESS | Tổng công cơ bản vượt mục tiêu kế hoạch | Cần planning_targets; ANNUAL tự lập từ monthly_shift_relief |
| EXCESS | Công vượt chuẩn năm và kế hoạch tháng, có OT sống | YEAR BALANCE / REPLAN |
| ADMIN_USE | Số ca ADMIN hỗ trợ ngoài lễ | Các luồng |
| ADMIN_FAIR | Lệch hỗ trợ ADMIN theo năm + tháng, chuẩn hóa khả năng tham gia | Các luồng |
| STABILITY | Số ô đổi → cụm sửa → mật độ theo ngày | Cần lịch gốc |
| HOLIDAY_KEEP / ANNOUNCED_KEEP | Giữ ô lễ / ngày đã công bố | Cần lịch gốc; ANNOUNCED cần khai báo ngày |
| TET_CORE_FAIR | Chia đều ngày lõi Tết | Cần core_days riêng |
| MIX_YEAR / MIX_MONTH | Cân tỷ lệ sáng/chiều | Tùy chọn |
| WEEKEND_FAIR | Cân ca cuối tuần ngoài lễ | Tùy chọn |
| REST_ISOLATED / REST_WEEKEND | Giảm OFF lẻ / tăng cuối tuần nghỉ trọn | Tùy chọn |
| ROTATION / PREFERENCES | Giảm đơn điệu loại ca / đáp ứng nguyện vọng mềm | Tùy chọn |

Không đưa EDIT_COUNT/EDIT_CLUSTER/EDIT_DAILY riêng vào ORDER công khai: dùng STABILITY để tránh lẫn tầng nội bộ. Đổi thứ tự mục tiêu có thể đổi rõ số ADMIN, số công vượt và mức xáo trộn; các kiểm thử cố ý có một cấu hình ADMIN_USE đứng đầu để minh họa đánh đổi này.
