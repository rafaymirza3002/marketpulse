"""Create/replace the Athena views in src/sql/views.sql. Run after terraform apply:
    python scripts/create_views.py
"""
import pathlib

import awswrangler as wr
import boto3

SQL = pathlib.Path(__file__).resolve().parents[1] / "src" / "sql" / "views.sql"
sess = boto3.Session(profile_name="marketpulse", region_name="ap-southeast-2")

text = "\n".join(line for line in SQL.read_text().splitlines() if not line.strip().startswith("--"))
for stmt in filter(None, (s.strip() for s in text.split(";"))):
    qid = wr.athena.start_query_execution(stmt, database="marketpulse", workgroup="marketpulse", boto3_session=sess)
    res = wr.athena.wait_query(qid, boto3_session=sess)
    print(res["Status"]["State"], "-", stmt.splitlines()[0])
