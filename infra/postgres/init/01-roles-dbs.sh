#!/bin/bash
# Chỉ chạy khi volume rỗng. Đổi schema = viết migration hoặc xóa volume.
set -euo pipefail

role() { # tên, mật khẩu, thuộc tính thêm
  psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres -v name="$1" -v pw="$2" <<SQL
CREATE ROLE :"name" LOGIN ${3:-} PASSWORD :'pw';
SQL
}

role cdc "$CDC_PASSWORD" REPLICATION
role ingest "$INGEST_DB_PASSWORD"
role agent_app "$APP_DB_PASSWORD"
role airflow "$AIRFLOW_DB_PASSWORD"
role litellm "$LITELLM_DB_PASSWORD"
role langfuse "$LANGFUSE_DB_PASSWORD"
role agent_state "$AGENT_DB_PASSWORD"

psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d postgres <<'SQL'
CREATE DATABASE capstone;
CREATE DATABASE airflow OWNER airflow;
CREATE DATABASE litellm OWNER litellm;
CREATE DATABASE langfuse OWNER langfuse;
CREATE DATABASE agent OWNER agent_state;
REVOKE CONNECT ON DATABASE capstone, airflow, litellm, langfuse, agent FROM PUBLIC;
GRANT CONNECT ON DATABASE capstone TO cdc, ingest, agent_app;
SQL

psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d capstone -f /docker-entrypoint-initdb.d/sql/capstone.sql
