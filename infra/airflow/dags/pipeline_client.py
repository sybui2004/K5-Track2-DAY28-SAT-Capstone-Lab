"""Gọi một bước của pipeline qua HTTP. Dữ liệu không đi qua Airflow."""
import os

import requests
from airflow.exceptions import AirflowException, AirflowFailException


def run_step(step: str, **context) -> bool:
    """Trả `changed`. 422 (vi phạm hợp đồng dữ liệu) làm task fail ngay, không retry."""
    r = requests.post(f"{os.environ['PIPELINE_URL']}/steps/{step}", json={"airflow_run_id": context["run_id"]},
                      headers={"Authorization": f"Bearer {os.environ['PIPELINE_TOKEN']}"}, timeout=300)
    if r.status_code == 422:
        raise AirflowFailException(f"{step}: {r.text[:2000]}")
    if r.status_code != 200:
        raise AirflowException(f"{step}: HTTP {r.status_code} {r.text[:500]}")
    print(f"{step}: {r.text[:2000]}")
    return r.json()["changed"]
