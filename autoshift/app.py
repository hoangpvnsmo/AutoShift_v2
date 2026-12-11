"""Small user-facing runners. Configuration and objective order are separate."""

from pathlib import Path
from datetime import datetime, timezone, timedelta
from tempfile import mkdtemp
from .snapshots import (
    load_snapshot,
    save_snapshot,
    latest_snapshot,
    restore_context,
    add_external_tasks,
)
from .reporting.html import export_report
from .reporting.audit import audit_schedule


def run(name, config, *, data, year=2027, shift_count=13, database=None):
    config = dict(config)
    data = Path(data)
    before = None
    if name in ("annual", "fresh"):
        if database is None:
            from .fixtures import demo_context

            ctx = demo_context(holidays=True, shift_count=shift_count)
            if year != 2027:
                raise ValueError(
                    "Synthetic fixture supports 2027 only; use DATABASE for other years"
                )
            print(
                "SYNTHETIC DEMO: sample hours/history. Set DATABASE to use your own prepared SQLite data.",
                flush=True,
            )
        else:
            from .storage.database import connect, require_schema
            from .storage.repository import Repository
            from .context import build_context

            with connect(database) as connection:
                require_schema(connection)
                ctx = build_context(
                    Repository(connection), f"{year}-01-01", f"{year}-12-31"
                )
        tasks = config.pop("external_tasks", [])
        ctx = add_external_tasks(ctx, tasks)
        if name == "annual":
            from .workflows.annual import run_annual

            result = run_annual(
                ctx,
                on_month=lambda m, p, r: print(m, p, flush=True),
                on_stage=lambda m, p, s: print(m, p, s, flush=True),
                **config,
            )
            filename = "annual_seed.json"
        else:
            from .workflows.annual import month_context
            from .workflows.fresh import run_fresh

            month = config.pop("month")
            ctx = month_context(ctx, month, {})
            result = run_fresh(ctx, on_stage=print, **config)
            filename = "fresh.json"
    else:
        source = config.pop("snapshot_path", None)
        if source is None:
            source = latest_snapshot(data, "annual_runs/*/annual_seed.json")
        print("SOURCE:", source, flush=True)
        ctx, before = load_snapshot(source, year=year, expected_shift=shift_count)
        ctx = add_external_tasks(ctx, config.pop("external_tasks", []))
        if name == "year_balance":
            from .workflows.year_balance import run_balance

            config.setdefault("allow_shift_reassignment", True)
            result = run_balance(ctx, before, **config)
            filename = "year_balanced.json"
        elif name == "replan":
            from .workflows.replan import run_replan

            result = run_replan(ctx, before, **config)
            filename = "replan.json"
        elif name in ("repair", "tet_repair"):
            if config.get("as_of") is None:
                raise ValueError(
                    "Declare as_of with timezone, e.g. 2027-07-20T09:00:00+07:00"
                )
            from .workflows.repair import run_repair, run_tet_repair

            result = (run_tet_repair if name == "tet_repair" else run_repair)(
                ctx, before, **config
            )
            filename = "tet_repair.json" if name == "tet_repair" else "repair.json"
        else:
            raise ValueError("Unknown workflow: " + name)
        result["source"] = str(Path(source).resolve())
    result["workflow"] = name.upper()
    result["version"] = "8.5"
    if result.get("schedule"):
        ctx = restore_context(result["context"]) if result.get("context") else ctx
        result["audit"] = audit_schedule(
            ctx,
            result["schedule"],
            before=before,
            editable_from=result.get("effective_from")
            or (result["plan"]["future"][0] + "-01" if "plan" in result else None),
            month=result.get("month"),
            tet_core_days=result.get("tet_core_days", ()),
        )
        if not result["audit"]["validation"]["valid"]:
            raise ValueError("Final export independently rejected")
    data.mkdir(parents=True, exist_ok=True)
    tag = datetime.now(timezone(timedelta(hours=7))).strftime("%Y%m%d_%H%M%S")
    folder = Path(mkdtemp(prefix=tag + "_", dir=_folder(data, name)))
    save_snapshot(result, folder / filename)
    export_report(
        ctx,
        result,
        folder / (filename.replace(".json", ".html")),
        before=before,
        title=name.upper(),
    )
    print("STATUS:", result["status"], flush=True)
    print("OUTPUT:", folder / filename, flush=True)
    return result


def _folder(data, name):
    path = data / (name + "_runs")
    path.mkdir(exist_ok=True)
    return path
