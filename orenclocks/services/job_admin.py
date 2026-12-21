"""Validate job imports and apply job changes inside the action transaction."""

import csv
from io import StringIO

from orenclocks.errors import Problem
from orenclocks.repositories import job_admin as repo
from orenclocks.repositories import management as catalog
from orenclocks.services import management

_HEADER = "name,job_number,site_address"
_IMPORT_LIMIT = 50


def parse_csv(value):
    """Validate the complete file on both preview and submit, without reserving names."""
    if not isinstance(value, str):
        raise Problem(400, "invalid_body", "Supply the job CSV as UTF-8 text.")
    source = StringIO(value.removeprefix("\ufeff"), newline="")
    if source.readline().rstrip("\r\n") != _HEADER:
        raise Problem(400, "invalid_body", f"The first line must be exactly {_HEADER}")
    jobs = []
    try:
        for number, row in enumerate(csv.reader(source, strict=True), start=2):
            if len(jobs) == _IMPORT_LIMIT:
                raise Problem(400, "invalid_body", f"Import at most {_IMPORT_LIMIT} jobs at a time.")
            if len(row) != 3 or not all(field.isprintable() for field in row):
                raise Problem(400, "invalid_body", f"CSV row {number} must have three single-line fields.")
            name, job_number, site_address = row
            try:
                name = management.text(name)
                metadata = management.item_metadata(
                    "jobs", {"job_number": job_number, "site_address": site_address}
                )
            except Problem as exc:
                raise Problem(400, "invalid_body", f"Check CSV row {number}. {exc.message}") from None
            jobs.append({"name": name, **metadata})
    except csv.Error:
        raise Problem(400, "invalid_body", f"Check the quotation marks in CSV row {len(jobs) + 2}.") from None
    if not jobs:
        raise Problem(400, "invalid_body", "Include at least one job below the CSV header.")
    return jobs


def import_jobs(conn, actor, jobs):
    # Order competing imports even when two files list the same jobs in reverse.
    catalog.organization(conn, actor["org_id"], lock=True)
    for number, job in enumerate(jobs, start=2):
        try:
            management.create_item(conn, actor, "jobs", job["name"], job)
        except Problem as exc:
            if exc.code != "name_taken":
                raise
            # The action savepoint rolls back all earlier jobs and their events.
            raise Problem(
                409, "name_taken", f"CSV row {number} repeats a job name or number. No jobs were imported."
            ) from None
    return {"created": len(jobs)}, 201


def _selection(conn, actor, job_id, requested):
    org = actor["org_id"]
    # Wait for other assignments first, then take a fresh snapshot of their links.
    job = catalog.lock_item(conn, org, "jobs", job_id)
    if job is None:
        raise Problem(404, "not_found", "Job not found.")
    phases = repo.lock_phases(conn, org, job_id, requested)
    if requested - {p["id"] for p in phases}:
        raise Problem(404, "not_found", "Phase not found.")
    active = {p["id"] for p in phases if p["active"]}
    current = {p["id"] for p in phases if p["active"] and p["assigned"]}
    return job, current, active


def _apply(conn, actor, job, current, desired):
    # Write only differences. Each changed pair gets its usual before/after audit.
    for phase_id in sorted(current ^ desired):
        pair = {"job_id": job["id"], "phase_id": phase_id, "active": phase_id in desired}
        management.set_job_phase(conn, actor, pair)
    summary = {key: job[key] for key in ("id", "name", "active")}
    return {"job": summary, "phase_ids": sorted(desired)}


def replace_phases(conn, actor, job_id, expected, desired):
    job, current, active = _selection(conn, actor, job_id, expected | desired)
    if not job["active"]:
        raise Problem(409, "inactive_pair", "Restore this job before changing its phases.")
    if current != expected:
        raise Problem(409, "stale_job_phases", "Allowed phases changed. Review the list and try again.")
    if desired - active:
        raise Problem(409, "inactive_pair", "A selected phase is archived. Review the current list.")
    return _apply(conn, actor, job, current, desired), 200


def duplicate(conn, actor, job_id, name, metadata):
    _, current, _ = _selection(conn, actor, job_id, set())
    job, status = management.create_item(conn, actor, "jobs", name, metadata)
    return _apply(conn, actor, job, set(), current), status
