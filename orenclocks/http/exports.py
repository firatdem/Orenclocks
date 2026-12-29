"""Recompute filtered time reports at download time."""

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


def _csv_chunks(header, rows):
    # The bounded query finishes before the response starts. Sending chunks
    # avoids a second full-size copy and holding a DB connection for slow clients.
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(header)
    for row in rows:
        writer.writerow(row)
        if stream.tell() >= 32_768:
            yield stream.getvalue()
            stream.seek(0)
            stream.truncate()
    if stream.tell():
        yield stream.getvalue()


def _worker_values(worker):
    return [worker["worker_id"], _spreadsheet_text(worker["worker_name"])]


def _csv_response(filters, kind, header, records):
    start, end = filters["start"], filters["end"]
    prefix = kind
    for key in ("worker", "job", "phase"):
        selected = filters[key + "_id"]
        if selected is not None:
            prefix += f"-{key}-{selected}"
    return Response(
        _csv_chunks(header, records),
        mimetype="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{prefix}-{start}-{end}.csv"'},
    )


def _download(report, filters, kind, columns, rows, values):
    header = [*columns, "Start date", "End date (exclusive)", "Time zone", "Job ID", "Phase ID"]
    records = (
        [*values(row), report["start"], report["end"], report["timezone"], row["job_id"], row["phase_id"]]
        for row in rows
    )
    return _csv_response(filters, kind, header, records)


@bp.get("/api/reports/attendance.csv")
@require("admin", "manager")
def download_attendance(actor):
    filters = report_parameters()
    report = management.attendance(actor, **filters)
    zone = ZoneInfo(report["timezone"])
    header = [
        "Day", "Worker ID", "Worker", "First in", "Last out", "Entries", "Open", "Hours", "Time zone",
        "Start date", "End date (exclusive)", "Worker filter ID", "Job filter ID", "Phase filter ID",
    ]
    estimates = any(row.get("estimated_count") for row in report["rows"])
    split = any("review_hours" in row for row in report["rows"])
    if estimates:
        header.append("Estimated ends")
    if split:
        header.extend(["Standard hours", "Hours to review", "Approved OT hours"])
    records = (
        [
            row["day"].isoformat(), *_worker_values(row),
            row["first_in"].astimezone(zone).isoformat(),
            row["last_out"].astimezone(zone).isoformat() if row["last_out"] else "",
            row["entry_count"], row["open_count"], row["total_hours"], report["timezone"],
            report["start"], report["end"], filters["worker_id"], filters["job_id"], filters["phase_id"],
            *([row.get("estimated_count", 0)] if estimates else []),
            *([row.get("standard_hours"), row.get("review_hours"), row.get("approved_hours")] if split else []),
        ]
        for row in report["rows"]
    )
    return _csv_response(filters, "attendance", header, records)


@bp.get("/api/reports.csv")
@require("admin", "manager")
def download_report(actor):
    filters = report_parameters()
    report = management.review(actor, **filters, include_entries=False)
    worker = report["summary"]["worker"]
    identity = _worker_values(worker) if worker else []
    columns = ["Worker ID", "Worker"] if worker else []
    columns.extend(["Job", "Phase", "Entries", "Distinct workers", "Hours"])
    estimates = report["summary"].get("estimated_count")
    if estimates:
        columns.append("Estimated ends")

    def values(row):
        return [
            *identity,
            _spreadsheet_text(row["job_name"]),
            _spreadsheet_text(row["phase_name"]),
            row["entry_count"],
            row["distinct_workers"],
            row["total_hours"],
            *([row.get("estimated_count", 0)] if estimates else []),
        ]

    return _download(report, filters, "hours", columns, report["rows"], values)


@bp.get("/api/reports/entries.csv")
@require("admin", "manager")
def download_entries(actor):
    filters = report_parameters()
    report = management.completed_entries(actor, **filters)
    zone = ZoneInfo(report["timezone"])
    columns = ["Worker ID", "Worker", "Entry ID", "Job", "Phase", "Started", "Ended", "Hours"]
    estimates = any(row.get("estimated_end") for row in report["entries"])
    if estimates:
        columns.append("Estimated end")

    def values(row):
        return [
            *_worker_values(row),
            row["id"],
            _spreadsheet_text(row["job_name"]),
            _spreadsheet_text(row["phase_name"]),
            row["started_at"].astimezone(zone).isoformat(),
            row["ended_at"].astimezone(zone).isoformat(),
            row["elapsed_hours"],
            *(["Yes" if row.get("estimated_end") else "No"] if estimates else []),
        ]

    return _download(report, filters, "entries", columns, report["entries"], values)
