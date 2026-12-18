"""Recompute completed hours for the requested period at download time."""

import csv
from io import StringIO
from zoneinfo import ZoneInfo

from flask import Blueprint, Response

from orenclocks.http.auth import require
from orenclocks.http.management import report_parameters
from orenclocks.services import management

bp = Blueprint("exports", __name__)


def _spreadsheet_text(value):
    # CSV quoting handles separators but spreadsheet readers may interpret formulas.
    if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


def _download(report, worker, kind, columns, rows):
    start, end = report["start"], report["end"]
    prefix = f"{kind}-worker-{worker['worker_id']}" if worker else kind
    identity = [worker["worker_id"], _spreadsheet_text(worker["worker_name"])] if worker else []
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    header = ["Worker ID", "Worker"] if worker else []
    writer.writerow([*header, *columns, "Start date", "End date (exclusive)", "Time zone"])
    for row in rows:
        writer.writerow([*identity, *row, start, end, report["timezone"]])
    return Response(
        stream.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{prefix}-{start}-{end}.csv"'},
    )


@bp.get("/api/reports.csv")
@require("admin", "manager")
def download_report(actor):
    report = management.review(actor, *report_parameters(), include_entries=False)
    columns = ["Job", "Phase", "Entries", "Distinct workers", "Hours"]
    rows = (
        [
            _spreadsheet_text(row["job_name"]),
            _spreadsheet_text(row["phase_name"]),
            row["entry_count"],
            row["distinct_workers"],
            row["total_hours"],
        ]
        for row in report["rows"]
    )
    return _download(report, report["summary"]["worker"], "hours", columns, rows)


@bp.get("/api/reports/entries.csv")
@require("admin", "manager")
def download_entries(actor):
    report = management.completed_entries(actor, *report_parameters())
    zone = ZoneInfo(report["timezone"])
    columns = ["Entry ID", "Job", "Phase", "Started", "Ended", "Hours"]
    rows = (
        [
            row["id"],
            _spreadsheet_text(row["job_name"]),
            _spreadsheet_text(row["phase_name"]),
            row["started_at"].astimezone(zone).isoformat(),
            row["ended_at"].astimezone(zone).isoformat(),
            row["elapsed_hours"],
        ]
        for row in report["entries"]
    )
    return _download(report, report["worker"], "entries", columns, rows)
