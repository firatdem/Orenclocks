"""Download the same aggregate rows and period shown on the Reports screen."""

import csv
from io import StringIO

from flask import Blueprint, Response, request

from orenclocks.http.auth import require
from orenclocks.services import management

bp = Blueprint("exports", __name__)


def _spreadsheet_text(value):
    # CSV quoting handles separators but spreadsheet readers may interpret formulas.
    if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


@bp.get("/api/reports.csv")
@require("admin", "manager")
def download_report(actor):
    start, end = request.args.get("start"), request.args.get("end")
    bounds = management.period(start, end, actor["timezone"])
    rows = management.report(actor, bounds)
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(
        [
            "Job",
            "Phase",
            "Entries",
            "Distinct workers",
            "Hours",
            "Start date",
            "End date (exclusive)",
            "Time zone",
        ]
    )
    for row in rows:
        writer.writerow(
            [
                _spreadsheet_text(row["job_name"]),
                _spreadsheet_text(row["phase_name"]),
                row["entry_count"],
                row["distinct_workers"],
                row["total_hours"],
                start,
                end,
                actor["timezone"],
            ]
        )
    return Response(
        stream.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f'attachment; filename="hours-{start}-{end}.csv"'},
    )
