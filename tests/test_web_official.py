"""Official imports are immutable display records, never solver/business inputs."""

from copy import deepcopy
from io import BytesIO
import sqlite3

import pytest
from openpyxl import load_workbook

from autoshift.rules import validate
from autoshift_web.official import MAX_FILE_BYTES
from autoshift_web.store import decode
from test_web import action, draft, web  # Reuse the independently validated roster fixture.

MONTH = "2027-01"
URL = f"/api/months/{MONTH}"


def approved_file(web):
    client, *_ = web
    vid, jid = draft(web)
    result = action(client, "approve", jid)
    assert result.status_code == 200, result.text
    result = client.get(URL + "/export?view=approved")
    assert result.status_code == 200
    return result.content, vid


def edit_file(content, edit):
    book = load_workbook(BytesIO(content))
    edit(book[MONTH])
    out = BytesIO()
    book.save(out)
    book.close()
    return out.getvalue()


def upload(client, content, *, preview=False, approved=None, record=None, **kwargs):
    params = {"filename": "lich-chinh-thuc.xlsx"}
    if not preview:
        params["expected_approved_id"] = approved
        if record is not None:
            params["expected_record_id"] = record
    return client.post(URL + "/official" + ("/preview" if preview else ""),
                       params=params, content=content, **kwargs)


def business_snapshot(app):
    store = app.state.store
    with store.connection() as conn:
        year, mapping, roster = store.compose(conn, 2027)
        state = store.state(conn, MONTH)
        state.pop("official_record_id")
        return year, mapping, roster, state


def test_preview_roundtrip_does_not_write_and_import_keeps_business_source(web):
    client, app, ctx, original, _ = web
    content, approved = approved_file(web)
    baseline = business_snapshot(app)
    stats = client.get("/api/years/2027/statistics").json()
    history = client.get(URL + "/records").json()
    assert len(history) == 1 and history[0]["kind"] == "approved"
    preview = upload(client, content, preview=True)
    assert preview.status_code == 200, preview.text
    assert preview.json()["changed_cells"] == 0
    assert business_snapshot(app) == baseline
    assert client.get(URL + "/records").json() == history

    # Deliberately break all staffing rules on day 1. Imports must accept this
    # offline-agreed schedule without invoking the business rule validator.
    content = edit_file(content, lambda s: [setattr(s.cell(r, 3), "value", None)
                                           for r in range(3, 3 + len(original[next(iter(original))]))])
    preview = upload(client, content, preview=True)
    assert preview.status_code == 200, preview.text
    roster = {d: {int(i): c for i, c in row.items()} for d, row in preview.json()["schedule"].items()}
    assert not validate(ctx, roster).valid
    result = upload(client, content, approved=approved)
    assert result.status_code == 200, result.text
    official_id = result.json()["id"]
    display = client.get(URL + "?view=display").json()
    assert display["kind"] == "official"
    assert display["schedule"] == preview.json()["schedule"]
    assert display["statistics"] == []
    assert display["official"]["based_on_current_approved"]
    assert business_snapshot(app) == baseline
    assert client.get("/api/years/2027/statistics").json() == stats
    assert client.get(URL + "?view=approved").json()["version_id"] == approved
    assert client.get(URL + "/export?view=display").content == content
    assert client.get(URL + f"/records/{official_id}/file").content == content


def test_repeated_uploads_keep_original_files_and_reject_stale_pointer(web):
    client, app, *_ = web
    content, approved = approved_file(web)
    first = upload(client, content, approved=approved).json()
    # Same code content reuses the month version but retains each import event.
    second = upload(client, content, approved=approved, record=first["id"]).json()
    assert first["id"] != second["id"]
    assert first["version_id"] == second["version_id"]
    assert upload(client, content, approved=approved, record=first["id"]).status_code == 409
    records = client.get(URL + "/records").json()
    assert len(records) == 3
    assert [r["id"] for r in records if r["current"]] == [second["id"]]
    assert client.get(URL + f'?record_id={first["id"]}').json()["official"]["id"] == first["id"]
    with app.state.store.connection(write=True) as conn:
        with pytest.raises(sqlite3.IntegrityError, match="immutable month record"):
            conn.execute("UPDATE month_records SET filename='changed' WHERE id=?", (first["id"],))
    assert client.get(URL + f'/records/{first["id"]}/file').content == content
    assert client.post("/api/years/2027/clear", json={"confirmation": "XOA 2027"}).status_code == 200
    with app.state.store.connection() as conn:
        assert not conn.execute("SELECT 1 FROM month_records").fetchone()
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()


def test_new_approved_source_keeps_official_and_detects_preview_conflict(web):
    client, app, *_ = web
    content, approved = approved_file(web)
    official = upload(client, content, approved=approved).json()
    source = business_snapshot(app)
    # Simulate another connection finishing a newer approved repair while the
    # uploader is looking at its preview; importing must not overwrite that work.
    with app.state.store.connection(write=True) as conn:
        next_roster = deepcopy(source[2])
        next_roster["2027-01-01"][1] = "CT"
        next_id = app.state.store.save_month(conn, MONTH, next_roster, "manager")
        conn.execute("UPDATE month_states SET approved_id=? WHERE month=?", (next_id, MONTH))
    response = upload(client, content, approved=approved, record=official["id"])
    assert response.status_code == 409
    view = client.get(URL + "?view=display").json()
    assert view["official"]["id"] == official["id"]
    assert not view["official"]["based_on_current_approved"]
    assert client.get(URL + "?view=approved").json()["version_id"] == next_id
    assert client.get(URL + f'?record_id={client.get(URL + "/records").json()[-1]["id"]}').json()["version_id"] == approved


def test_import_does_not_stale_pending_repair_and_worker_reads_approved(web, monkeypatch):
    client, app, *_ = web
    content, approved = approved_file(web)
    assert action(client, "reopen").status_code == 200
    candidate, jid = draft(web)
    before = business_snapshot(app)
    assert upload(client, content, approved=approved).status_code == 200
    assert business_snapshot(app) == before
    assert action(client, "approve", jid).status_code == 200
    # Jobs capture the canonical business map, never the official import pointer.
    assert action(client, "reopen").status_code == 200
    class Process:
        pid = 123456
        def poll(self): return 0
    monkeypatch.setattr("autoshift_web.jobs.subprocess.Popen", lambda *a, **k: Process())
    job = app.state.jobs.submit("repair", 2027, MONTH, {}, "manager")
    with app.state.store.connection() as conn:
        row = app.state.store.one(conn, "SELECT * FROM jobs WHERE id=?", (job,))
        assert decode(row["source_months_json"])[MONTH] == candidate


@pytest.mark.parametrize("case", ["missing_id", "duplicate_id", "unknown_id", "missing_day", "duplicate_day", "wrong_month", "bad_code", "formula"])
def test_bad_file_never_changes_any_pointer(web, case):
    client, app, *_ = web
    content, approved = approved_file(web)
    def edit(sheet):
        if case == "missing_id": sheet.cell(3, 1).value = None
        elif case == "duplicate_id": sheet.cell(4, 1).value = sheet.cell(3, 1).value
        elif case == "unknown_id": sheet.cell(3, 1).value = 99999
        elif case == "missing_day": sheet.cell(2, 3).value = None
        elif case == "duplicate_day": sheet.cell(2, 4).value = sheet.cell(2, 3).value
        elif case == "wrong_month": sheet.title = "2027-02"; sheet.cell(1, 1).value = "2027-02"
        elif case == "bad_code": sheet.cell(3, 3).value = "XX"
        else: sheet.cell(3, 3).value = '=1+1'
    broken = edit_file(content, edit)
    before = business_snapshot(app)
    for preview in (True, False):
        response = upload(client, broken, preview=preview, approved=approved)
        assert response.status_code == 400, response.text
    assert business_snapshot(app) == before
    assert len(client.get(URL + "/records").json()) == 1


def test_codes_blanks_dates_and_reordered_rows_are_read_by_id(web):
    client, *_ = web
    content, approved = approved_file(web)
    def edit(sheet):
        a, b = [c.value for c in sheet[3]], [c.value for c in sheet[4]]
        for col, value in enumerate(b, 1): sheet.cell(3, col).value = value
        for col, value in enumerate(a, 1): sheet.cell(4, col).value = value
        for col, value in enumerate([1, 2.0, "3", "ĐT", "BKĐ", "ct", "t", None], 3):
            sheet.cell(3, col).value = value
        from datetime import date
        sheet.cell(2, 3).value = date(2027, 1, 1)
    changed = edit_file(content, edit)
    view = upload(client, changed, preview=True).json()
    book = load_workbook(BytesIO(changed)); employee = str(book[MONTH].cell(3, 1).value); book.close()
    assert [view["schedule"][f"2027-01-{day:02}"][employee] for day in range(1, 9)] == ["1", "2", "3", "DT", "BKD", "CT", "T", "OFF"]


def test_access_limits_missing_approval_and_cross_month_history(web):
    client, app, *_ = web
    assert upload(client, b"no file", preview=True).status_code == 409  # No approval yet.
    content, approved = approved_file(web)
    official = upload(client, content, approved=approved).json()["id"]
    assert client.get(f"/api/months/2027-02?record_id={official}").status_code == 400
    assert client.get(f"/api/months/2027-02/records/{official}/file").status_code == 400
    assert upload(client, b"broken", preview=True).status_code == 400
    assert upload(client, b"x" * (MAX_FILE_BYTES + 1), preview=True).status_code == 400
    assert upload(client, content, preview=True, headers={"x-csrf-token": "wrong"}).status_code == 403
    assert upload(client, content, preview=True, headers={"origin": "https://elsewhere.example"}).status_code == 403
    # An authenticated viewer may read/export but cannot preview or apply uploads.
    with app.state.store.connection(write=True) as conn:
        conn.execute("UPDATE users SET role='viewer' WHERE username='manager'")
    assert upload(client, content, preview=True).status_code == 403
    assert upload(client, content, approved=approved, record=official).status_code == 403
    assert client.get(URL + "/export?view=display").content == content


def test_default_display_falls_back_and_migration_preserves_existing_data(web):
    client, app, *_ = web
    assert client.get(URL + "?view=display").json()["display_fallback"]
    content, approved = approved_file(web)
    view = client.get(URL + "?view=display").json()
    assert view["status"] == "approved" and view["display_fallback"]
    assert client.get(URL + "?view=official").json()["status"] == "missing"
    before = business_snapshot(app)
    with app.state.store.connection(write=True) as conn:
        conn.execute("DELETE FROM month_records")
        conn.execute("ALTER TABLE month_states DROP COLUMN official_record_id")
        conn.execute("UPDATE web_meta SET value='1' WHERE key='schema_version'")
    app.state.store.initialize()
    app.state.store.initialize()
    assert business_snapshot(app) == before
    records = client.get(URL + "/records").json()
    assert len(records) == 1 and records[0]["version_id"] == approved
    assert records[0]["note"]
    assert upload(client, content, approved=approved).status_code == 200
