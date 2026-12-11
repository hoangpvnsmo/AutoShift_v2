"""Excel export of exactly the selected month, generated on the backend."""

from io import BytesIO
from openpyxl import Workbook
from openpyxl.formatting.rule import CellIsRule, FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.workbook.properties import CalcProperties


def _add_checks(book, sheet, days, people, previous):
    """Excel-only checks; COUNTIFS accepts both typed numbers and exported text."""
    if not people or not days:
        return
    rules = book.create_sheet("Quy tắc Excel")
    rules.append(
        [
            "ID",
            "Nhân sự",
            "ĐĐV phụ trách",
            "Ca ngày trước tháng (0 = chưa có lịch)",
            "ĐĐV theo hàng lịch",
            "Ca trước theo hàng lịch",
        ]
    )
    for person in people:
        rules.append(
            [
                person["id"],
                person["name"],
                int(bool(person.get("leader"))),
                previous.get(person["id"], 0),
            ]
        )
        rules.cell(rules.max_row, 2).data_type = "s"
    # Match by ID so filtering/sorting the visible roster does not misalign flags.
    metadata_end = len(people) + 1
    ids = f"$A$2:$A${metadata_end}"
    for row in range(2, metadata_end + 1):
        employee = f"'{sheet.title}'!$A{row + 1}"
        rules.cell(row, 5, f"=SUMIF({ids},{employee},$C$2:$C${metadata_end})")
        rules.cell(row, 6, f"=VLOOKUP({employee},$A$2:$D${metadata_end},4,FALSE)")
    rules.sheet_state = "hidden"
    staff_end = len(people) + 2
    check_start = staff_end + 1
    for label in (
        "Check_ĐĐVPT",
        "Check_gối ca (rule 2)",
        "Tổng số ca 1",
        "Tổng số ca 2",
        "Tổng số ca 3",
    ):
        sheet.append([None, label])
        sheet.cell(sheet.max_row, 2).font = Font(size=11, color="203E53")
        sheet.row_dimensions[sheet.max_row].height = 22
    leaders = f"'Quy tắc Excel'!$E$2:$E${metadata_end}"
    for index in range(len(days)):
        column = get_column_letter(index + 3)
        current = f"{column}$3:{column}${staff_end}"
        prior = (
            f"{get_column_letter(index + 2)}$3:"
            f"{get_column_letter(index + 2)}${staff_end}"
            if index
            else f"'Quy tắc Excel'!$F$2:$F${metadata_end}"
        )
        leader_counts = [
            f'COUNTIFS({current},"{shift}",{leaders},1)' for shift in (1, 2, 3)
        ]
        sheet.cell(
            check_start,
            index + 3,
            "=IF(OR("
            + ",".join(f"{count}<1" for count in leader_counts)
            + '),"Thiếu","OK")',
        )
        # Rule 2: each shift has someone who worked any shift the previous day.
        overlap_counts = [
            "("
            + "+".join(
                f'COUNTIFS({current},"{shift}",{prior},"{old}")' for old in (1, 2, 3)
            )
            + ")"
            for shift in (1, 2, 3)
        ]
        missing_overlap = ",".join(f"{count}<1" for count in overlap_counts)
        missing_label = (
            f'IF(COUNTIF({prior},0)>0,"Chưa có lịch","Thiếu")'
            if index == 0
            else '"Thiếu"'
        )
        overlap_formula = f'=IF(OR({missing_overlap}),{missing_label},"OK")'
        sheet.cell(check_start + 1, index + 3, overlap_formula)
        for shift in (1, 2, 3):
            sheet.cell(
                check_start + 1 + shift, index + 3, f'=COUNTIF({current},"{shift}")'
            )
        for row in range(check_start, check_start + 5):
            sheet.cell(row, index + 3).alignment = Alignment(
                horizontal="center",
                vertical="center",
                wrap_text=True,
            )
            sheet.cell(row, index + 3).font = Font(size=11, color="203E53")
    end_column = get_column_letter(len(days) + 2)
    status_range = f"C{check_start}:{end_column}{check_start + 1}"
    count_range = f"C{check_start + 2}:{end_column}{check_start + 4}"
    # Excel 2016 reads solid differential fills through their background color.
    # Set both channels explicitly, with opaque ARGB, for conditional formatting.
    good = PatternFill("solid", fgColor="FFC6EFCE", bgColor="FFC6EFCE")
    bad = PatternFill("solid", fgColor="FFFFC7CE", bgColor="FFFFC7CE")
    for status, fill in (
        ("OK", good),
        ("Thiếu", bad),
        ("Chưa có lịch", PatternFill("solid", fgColor="FFFFF2CC", bgColor="FFFFF2CC")),
    ):
        sheet.conditional_formatting.add(
            status_range,
            FormulaRule(formula=[f'C{check_start}="{status}"'], fill=fill),
        )
    for operator, fill in (("lessThan", bad), ("greaterThanOrEqual", good)):
        sheet.conditional_formatting.add(
            count_range,
            CellIsRule(operator=operator, formula=["3"], fill=fill),
        )
    if any(not previous.get(person["id"]) for person in people):
        sheet.row_dimensions[check_start + 1].height = 34


def export_month(view, *, previous=None):
    book = Workbook()
    book.calculation = CalcProperties(
        calcMode="autoNoTable",
        fullCalcOnLoad=True,
        forceFullCalc=True,
        iterate=True,
        iterateCount=100,
        iterateDelta=0.001,
    )
    sheet = book.active
    sheet.title = view["month"]
    last = len(view["days"]) + 7
    sheet.merge_cells(start_row=1, start_column=1, end_row=1, end_column=last)
    sheet.cell(1, 1, f"AutoShift · {view['month']} · {view['kind']} · {view['status']}")
    sheet.cell(1, 1).font = Font(size=14, color="17394B")
    sheet.row_dimensions[1].height = 24
    headers = (
        ["ID", "Nhân sự"]
        + [
            f"{d['day']}\n{['T2','T3','T4','T5','T6','T7','CN'][d['weekday']]}"
            for d in view["days"]
        ]
        + ["Công", "Đêm", "Ngày", "Chiều", "Lễ"]
    )
    sheet.append(headers)
    # Holiday headers are red; their body cells keep the personnel row color.
    day_colors = [
        "E9F3FB" if day["weekday"] > 4 and not day["holiday"] else None
        for day in view["days"]
    ]
    stats = {r["employee_id"]: r for r in view["statistics"]}
    edge = Side(style="thin", color="FFB7C3CE")
    duty_border = Border(left=edge, right=edge, top=edge, bottom=edge)
    people = sorted(view["employees"], key=lambda p: (p["role"] != "SHIFT", p["id"]))
    for person in people:
        codes = (
            view["schedule"].get(d["date"], {}).get(person["id"], "")
            for d in view["days"]
        )
        # Real numeric shifts avoid Excel's "number stored as text" triangles.
        # OFF is blank only in this export; the source roster remains unchanged.
        row = [person["id"], person["name"]] + [
            None if code == "OFF" else int(code) if code in ("1", "2", "3") else code
            for code in codes
        ]
        stat = stats.get(person["id"], {})
        counts = stat.get("counts", {})
        row += [
            stat.get("basic_work"),
            counts.get("1"),
            counts.get("2"),
            counts.get("3"),
            stat.get("holiday_work"),
        ]
        sheet.append(row)
        sheet.row_dimensions[sheet.max_row].height = 22
        for cell in sheet[sheet.max_row]:
            cell.alignment = Alignment(
                horizontal="left" if cell.column == 2 else "center",
                vertical="center",
            )
        # Names are text, even if they begin with an Excel formula character.
        sheet.cell(sheet.max_row, 2).data_type = "s"
        row_color = (
            "FFF7DE"
            if person["role"] == "ADMIN"
            else "F0EBF8" if person.get("leader") else "FBECEE"
        )
        sheet.cell(sheet.max_row, 2).fill = PatternFill("solid", fgColor=row_color)
        for cell, color in zip(
            sheet[sheet.max_row][2 : 2 + len(view["days"])], day_colors
        ):
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.font = Font(size=12, color="203E53")
            cell.fill = PatternFill("solid", fgColor=color or row_color)
            cell.border = duty_border
    for cell in sheet[2]:
        cell.fill = PatternFill("solid", fgColor="17394B")
        cell.font = Font(color="FFFFFF")
        cell.alignment = Alignment(horizontal="center", wrap_text=True)
    for cell, day, color in zip(
        sheet[2][2 : 2 + len(view["days"])], view["days"], day_colors
    ):
        cell.border = duty_border
        if day["holiday"]:
            cell.fill = PatternFill("solid", fgColor="FDEBEC")
            cell.font = Font(color="B43B44")
        elif color:
            cell.fill = PatternFill("solid", fgColor=color)
            cell.font = Font(color="203E53")
    sheet.row_dimensions[2].height = 36
    sheet.column_dimensions["A"].width = 7
    sheet.column_dimensions["B"].width = 26
    for n in range(3, last + 1):
        sheet.column_dimensions[get_column_letter(n)].width = 6
    sheet.freeze_panes = "C3"
    _add_checks(book, sheet, view["days"], people, previous or {})
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A3
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    output = BytesIO()
    book.save(output)
    return output.getvalue()
