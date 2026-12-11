"""Compare original/final assignments vertically inside the same table cell."""

from html import escape


def comparison_calendar(before, after, *, off_for_missing=False):
    def row_value(row, key):
        return row.get(key, row.get(str(key), "—"))

    days = sorted(set(before) | set(after))

    def stacked(a, b):
        return (
            escape(str(b))
            if a == b
            else '<span class="old" title="Trước">'
            + escape(str(a))
            + '</span><span class="new" title="Sau">'
            + escape(str(b))
            + "</span>"
        )

    parts = [
        '<section class="calendar-compare"><h2>Lịch trước / sau trong cùng ô</h2>',
        "<p>Ô đổi: trước ở trên, sau ở dưới. Ô giữ nguyên hiển thị một mã.</p>",
        "<style>.calendar-compare .scroll{overflow-x:auto}.calendar-compare table{border-collapse:collapse}.calendar-compare td,.calendar-compare th{border:1px solid #ccd3da;padding:5px;min-width:28px;text-align:center}.calendar-compare .old,.calendar-compare .new{display:block}.calendar-compare .old{border-bottom:1px dashed #ac8d48;color:#735015}.calendar-compare .new{font-weight:bold;color:#194a70}.calendar-compare .change{background:#fff1cd}</style>",
    ]
    for month in sorted({d[:7] for d in days}):
        selected = [d for d in days if d[:7] == month]
        ids = sorted(
            {
                int(i)
                for d in selected
                for row in (before.get(d, {}), after.get(d, {}))
                for i in row
            }
        )
        parts.append(
            "<h3>"
            + escape(month)
            + '</h3><div class="scroll"><table><tr><th>ID</th>'
            + "".join("<th>" + d[-2:] + "</th>" for d in selected)
            + "".join("<th>" + v + "</th>" for v in ("Công", "Đêm", "Sáng", "Chiều"))
            + "</tr>"
        )
        for i in ids:
            parts.append("<tr><th>" + str(i) + "</th>")
            for d in selected:
                a = str(row_value(before.get(d, {}), i))
                b = str(row_value(after.get(d, {}), i))
                if (
                    a == b
                    or off_for_missing
                    and a in ("OFF", "—")
                    and b in ("OFF", "—")
                ):
                    parts.append("<td>" + escape(b) + "</td>")
                else:
                    parts.append(
                        '<td class="change"><span class="old" title="Trước">'
                        + escape(a)
                        + '</span><span class="new" title="Sau">'
                        + escape(b)
                        + "</span></td>"
                    )
            for codes in (("1", "2", "3", "T", "CT", "DT"), ("1",), ("2",), ("3",)):
                a = sum(row_value(before.get(d, {}), i) in codes for d in selected)
                b = sum(row_value(after.get(d, {}), i) in codes for d in selected)
                parts.append(
                    '<td class="'
                    + ("change" if a != b else "")
                    + '">'
                    + stacked(a, b)
                    + "</td>"
                )
            parts.append("</tr>")
        parts.append("</table></div>")
    return "".join(parts) + "</section>"
