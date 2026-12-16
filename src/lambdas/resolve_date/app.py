"""mp-resolve-date: decide which day this pipeline run processes and build its QC query.

Input: {} (nightly: process yesterday UTC) or {"process_date": "YYYY-MM-DD"} (backfill).
Output: {"process_date": ..., "qc_sql": ...}
"""
import re
from datetime import datetime, timedelta, timezone

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def resolve(event, now=None):
    now = now or datetime.now(timezone.utc)
    d = (event or {}).get("process_date")
    if d:
        if not DATE_RE.match(d):
            raise ValueError(f"process_date must be YYYY-MM-DD, got {d!r}")
        datetime.strptime(d, "%Y-%m-%d")  # rejects 2026-13-40
    else:
        d = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    return d


def qc_sql(d):
    return (
        "SELECT CASE WHEN count(*) > 0 AND count_if(price IS NULL) = 0 THEN 'OK' ELSE 'FAIL' END "
        "FROM marketpulse.silver_prices "
        f"WHERE ingest_date = '{d}'"
    )


def handler(event, context):
    d = resolve(event)
    return {"process_date": d, "qc_sql": qc_sql(d)}
