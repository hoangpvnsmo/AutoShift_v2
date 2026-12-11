"""One before/after report layout for all 8.5 workflows."""

from pathlib import Path
from html import escape
from .calendar import comparison_calendar
from .audit import audit_schedule


def number(value):
    if value is None:
        return "—"
    return (
        f"{value:.3f}".rstrip("0").rstrip(".")
        if isinstance(value, float)
        else str(value)
    )


def table(title, columns, rows):
    return (
        "<h2>"
        + escape(title)
        + '</h2><div class="wrap"><table><thead><tr>'
        + "".join("<th>" + escape(c) + "</th>" for c in columns)
        + "</tr></thead><tbody>"
        + "".join(
            "<tr>"
            + "".join("<td>" + escape(number(v)) + "</td>" for v in row)
            + "</tr>"
            for row in rows
        )
        + "</tbody></table></div>"
    )


def export_report(ctx, result, path, *, before=None, title=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    schedule = result.get("schedule")
    header = """<!doctype html><html lang="vi"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>AutoShift 8.5</title><style>body{font:14px system-ui;color:#173149;background:#f5f8fc;margin:24px;line-height:1.55}main{max-width:1600px;margin:auto}h1{color:#164a72}h2{margin-top:30px}.wrap{overflow:auto;background:white;border-radius:8px}table{border-collapse:collapse;width:100%}th,td{border:1px solid #d7e1eb;padding:7px;text-align:right;white-space:nowrap}th{background:#e8f0f8;position:sticky;top:0}td:first-child,th:first-child{text-align:left}.note{background:#fff1d7;padding:14px;border-radius:8px}.cards{display:flex;gap:12px;flex-wrap:wrap}.card{background:white;padding:14px 20px;border:1px solid #d7e1eb;border-radius:10px}.card strong{display:block;font-size:24px;color:#175b8b}details{margin:18px 0}summary{cursor:pointer;font-weight:600}code{background:#e8eef5;padding:2px 5px}</style><main>"""
    h = [
        header,
        "<h1>" + escape(title or result.get("workflow", "AutoShift")) + " · 8.5</h1>",
        "<p>Trạng thái: <b>"
        + escape(result.get("status", "—"))
        + "</b> · "
        + escape(number(result.get("elapsed_seconds")))
        + " giây.</p>",
        "<p>Phương án đề xuất. FEASIBLE là nghiệm hợp lệ tìm được trong ngân sách, chưa chứng minh tối ưu toàn cục. Không tự phê duyệt lịch hoặc ghi SQLite.</p>",
    ]
    order = result.get("order", result.get("settings", {}).get("objective_order", []))
    if order:
        h.append("<p>ORDER: " + escape(" → ".join(order)) + "</p>")
    if not schedule:
        h.append(
            '<p class="note">Không có lịch hoàn chỉnh: '
            + escape(str(result.get("message", result.get("conflicts", ""))))
            + "</p></main></html>"
        )
        path.write_text("".join(h), encoding="utf-8")
        return None
    cut = result.get("effective_from") or (
        str(ctx.start[:4]) + "-" + str(result["plan"]["future"][0][-2:]) + "-01"
        if "plan" in result
        else None
    )
    month = result.get("month")
    core = result.get("tet_core_days", ())
    audit = audit_schedule(
        ctx, schedule, before=before, editable_from=cut, month=month, tet_core_days=core
    )
    h.append(
        '<div class="cards">'
        + "".join(
            '<div class="card">'
            + escape(label)
            + "<strong>"
            + escape(number(v))
            + "</strong></div>"
            for label, v in (
                ("Validator", audit["validation"]["status"]),
                ("Ô thay đổi", audit["changed_cells"]),
                ("Người ảnh hưởng", audit["affected_people"]),
                ("Tỷ lệ đổi (%)", 100 * audit["change_fraction"]),
                ("Ô lễ đổi", audit["holiday_changed_cells"]),
            )
        )
        + "</div>"
    )
    h.append(
        '<p class="note">Ô mới/chấm dứt không có phân công được quy về OFF khi đếm thay đổi. Q = công cơ bản + OT ca + OT công việc ngoài giờ đã khai, quy đổi 480 phút/công. Với SHIFT: đêm +45 phút, sáng/chiều +30 phút. ADMIN giữ đúng công cơ bản chuẩn tháng; OT ca trong bảng này tính cho SHIFT. BKĐ chỉ khóa ngày, không làm giảm công chuẩn hay quyền được chia công. Mục tiêu đêm theo thời gian thực sự tham gia; biên ±1 quanh mục tiêu không đồng nghĩa chênh cao nhất–thấp nhất ≤1.</p>'
    )
    rows = []
    for p in audit["annual"]:
        i = p["employee_id"]
        old_basic = (
            sum(
                before.get(d, {}).get(i) in ("1", "2", "3", "T", "CT", "DT")
                for d in ctx.days
            )
            if before
            else None
        )
        rows.append(
            [
                i,
                p["name"],
                p["months"],
                old_basic,
                p["basic"],
                p["standard"],
                p["shift_ot_minutes"] / 480,
                p["task_ot_minutes"] / 480,
                p["q"],
                p["difference"],
                p["night"],
                p["night_target"],
                p["night_deviation"],
                p["morning"],
                p["afternoon"],
            ]
        )
    h.append(
        table(
            "Công và ca cả năm",
            [
                "ID",
                "Tên",
                "Tháng tham gia",
                "Công trước",
                "Công sau",
                "Chuẩn",
                "OT ca (công)",
                "OT ngoài (công)",
                "Q sau",
                "Q − chuẩn",
                "Đêm",
                "Đêm mục tiêu",
                "Lệch đêm",
                "Sáng",
                "Chiều",
            ],
            rows,
        )
    )
    scored = result.get("result", result.get("fairness", {}))
    scores = scored.get("scores", {})
    if scores:
        h.append(
            table(
                "Điểm mục tiêu và đối soát",
                ["Mục tiêu", "Điểm nguyên"],
                [
                    [n, scores[n]]
                    for n in (
                        "HOLIDAY_FAIR",
                        "TET_CORE_FAIR",
                        "NIGHT_YEAR",
                        "NIGHT_MONTH",
                        "EXCESS",
                        "WORK_YEAR",
                        "WORK_MONTH",
                        "ADMIN_USE",
                        "ADMIN_FAIR",
                        "EDIT_COUNT",
                        "EDIT_CLUSTER",
                        "EDIT_DAILY",
                    )
                    if n in scores
                ],
            )
        )
    settings = result.get("settings", {})
    if "shift_basic_budget" in settings:
        h.append(
            '<p class="note">Ngân sách công cơ bản nhóm SHIFT của bước sửa hợp lệ: '
            + escape(str(settings["shift_basic_budget"]))
            + " công; sau repair: "
            + escape(str(settings["shift_basic_after"]))
            + " công. Giữ ngân sách: "
            + escape(str(settings["preserve_work_budget"]))
            + ". Không tự tăng tổng công nhóm chỉ để giảm ADMIN.</p>"
        )
    if result.get("changes_summary"):
        h.append(
            table(
                "Tỷ lệ thay đổi theo ô yêu cầu",
                ["Chỉ tiêu", "Giá trị"],
                [
                    [k, v]
                    for k, v in result["changes_summary"].items()
                    if k != "affected_ids"
                ],
            )
        )
    h.append(
        table(
            "Lễ theo từng đợt — trước / sau và phần chia",
            [
                "Đợt",
                "Ngày",
                "ID",
                "Vai trò",
                "Trước",
                "Sau",
                "Phần nguyên",
                "Ngày đủ điều kiện",
            ],
            [
                [
                    e["name"] + (" · LÕI TẾT" if e["core"] else ""),
                    e["days"][0] + " → " + e["days"][-1],
                    p["employee_id"],
                    p["role"],
                    p["before"],
                    p["after"],
                    p["target_floor"],
                    p["exposure"],
                ]
                for e in audit["holidays"]
                for p in e["people"]
            ],
        )
    )
    h.append(
        table(
            "Kiểm tra tổng ADMIN trong lễ",
            ["Đợt", "ADMIN mục tiêu", "ADMIN thực tế"],
            [
                [e["name"], e["admin_target"], e["admin_actual"]]
                for e in audit["holidays"]
            ],
        )
    )
    monthly_fair = scored.get("monthly", {})
    if isinstance(monthly_fair, dict) and monthly_fair.get("rows"):
        h.append(
            table(
                "Mục tiêu công và đêm từng tháng",
                [
                    "Tháng",
                    "ID",
                    "Công cơ bản",
                    "Q",
                    "Q mục tiêu",
                    "Lệch Q",
                    "Đêm",
                    "Đêm mục tiêu",
                    "Lệch đêm",
                    "Trong biên công/đêm/sáng chiều",
                ],
                [
                    [
                        r[k]
                        for k in (
                            "month",
                            "employee_id",
                            "basic",
                            "actual_q",
                            "target_q",
                            "work_deviation_q",
                            "night",
                            "night_target",
                            "night_deviation",
                            "within_bands",
                        )
                    ]
                    for r in monthly_fair["rows"]
                ],
            )
        )
    elif scored.get("fairness", {}).get("monthly", {}).get("rows"):
        # YEAR BALANCE nests its independent participation report.
        fair = scored["fairness"]["monthly"]
        h.append(
            table(
                "Mục tiêu công và đêm từng tháng",
                [
                    "Tháng",
                    "ID",
                    "Q",
                    "Q mục tiêu",
                    "Lệch Q",
                    "Đêm",
                    "Đêm mục tiêu",
                    "Lệch đêm",
                ],
                [
                    [
                        r[k]
                        for k in (
                            "month",
                            "employee_id",
                            "actual_q",
                            "target_q",
                            "work_deviation_q",
                            "night",
                            "night_target",
                            "night_deviation",
                        )
                    ]
                    for r in fair["rows"]
                ],
            )
        )
    h.append("<details><summary>Công và OT chi tiết từng tháng</summary>")
    h.append(
        table(
            "Tổng hợp tháng",
            [
                "Tháng",
                "ID",
                "Vai trò",
                "Công",
                "Chuẩn",
                "OT ca (phút)",
                "OT ngoài (phút)",
                "Q",
                "Q − chuẩn",
                "Đêm",
                "Sáng",
                "Chiều",
                "CT",
                "ĐT",
                "BKĐ",
            ],
            [
                [
                    p[k]
                    for k in (
                        "month",
                        "employee_id",
                        "role",
                        "basic",
                        "standard",
                        "shift_ot_minutes",
                        "task_ot_minutes",
                        "q",
                        "difference",
                        "night",
                        "morning",
                        "afternoon",
                        "ct",
                        "dt",
                        "bkd",
                    )
                ]
                for p in audit["monthly"]
            ],
        )
    )
    h.append("</details><details><summary>Log tối ưu</summary>")
    stages = result.get("stages", [])
    if not stages and result.get("monthly_reports"):
        stages = [
            dict(s, month=m)
            for m, r in result["monthly_reports"].items()
            for s in r["stages"]
            if m == r.get("block", [m])[0]
        ]
    h.append(
        table(
            "Các bước thực sự đã chạy",
            ["Tháng", "Pha", "Mục tiêu", "Trạng thái", "Điểm", "Bound", "Giây"],
            [
                [
                    s.get(k)
                    for k in (
                        "month",
                        "phase",
                        "name",
                        "status",
                        "value",
                        "bound",
                        "seconds",
                    )
                ]
                for s in stages
            ],
        )
    )
    h.append("</details>")
    selected = {d: row for d, row in schedule.items() if not month or d[:7] == month}
    original = {d: (before or schedule).get(d, {}) for d in selected}
    h.append(comparison_calendar(original, selected, off_for_missing=True))
    h.append("</main></html>")
    path.write_text("".join(h), encoding="utf-8")
    return audit
