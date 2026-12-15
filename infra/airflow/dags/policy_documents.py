"""Mỗi 10 phút: tài liệu chính sách JSON -> Bronze -> Silver -> hợp đồng dữ liệu -> Qdrant."""
from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.python import PythonOperator, ShortCircuitOperator

from pipeline_client import run_step

with DAG(
    "policy_documents",
    schedule="*/10 * * * *",
    start_date=datetime(2026, 1, 1),
    catchup=False,
    max_active_runs=1,
    dagrun_timeout=timedelta(minutes=10),
    default_args={"retries": 2, "retry_delay": timedelta(seconds=15)},
    tags=["day28"],
):
    tasks = [ShortCircuitOperator(task_id="docs_to_bronze", python_callable=run_step, op_args=["docs_bronze"])]
    for task_id, step in [("docs_to_silver", "docs_silver"), ("docs_contract_check", "docs_contract"), ("docs_to_qdrant", "docs_embed")]:
        tasks.append(PythonOperator(task_id=task_id, python_callable=run_step, op_args=[step]))
        tasks[-2] >> tasks[-1]
