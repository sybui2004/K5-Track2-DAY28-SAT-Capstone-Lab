"""Mỗi phút: Kafka -> Bronze -> Silver -> hợp đồng dữ liệu -> Gold -> công bố."""
from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.python import PythonOperator, ShortCircuitOperator

from pipeline_client import run_step

with DAG(
    "cdc_lakehouse",
    schedule="* * * * *",
    start_date=datetime(2026, 1, 1),
    catchup=False,
    max_active_runs=1,
    dagrun_timeout=timedelta(minutes=10),
    default_args={"retries": 2, "retry_delay": timedelta(seconds=15)},
    tags=["day28"],
):
    tasks = [ShortCircuitOperator(task_id="cdc_to_bronze", python_callable=run_step, op_args=["bronze"])]
    for task_id, step in [("bronze_to_silver", "silver"), ("contract_check", "contract"), ("silver_to_gold", "gold"), ("publish", "publish")]:
        tasks.append(PythonOperator(task_id=task_id, python_callable=run_step, op_args=[step]))
        tasks[-2] >> tasks[-1]
