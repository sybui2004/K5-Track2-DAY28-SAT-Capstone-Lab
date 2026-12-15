#!/bin/sh
# Healthcheck kiêm tự chữa. Debezium bỏ cuộc hẳn nếu Postgres chưa dậy đúng lúc nó khởi động lại, còn Kafka Connect không tự
# chạy lại task FAILED: CDC chết âm thầm. Ở đây task FAILED được chạy lại, và container báo unhealthy tới khi nó chạy được.
set -eu
# Mất Kafka thì Connect bỏ rơi task cũ, thread của nó giữ replication slot mãi và task mới không đọc được ("slot is active").
# Một task có 3 thread debezium-postgresconnector-*; nhiều hơn là có task mồ côi, chỉ khởi động lại cả tiến trình mới hết.
if [ "$(cat /proc/1/task/*/comm 2>/dev/null | grep -c '^debezium-postgr')" -gt 3 ]; then
  echo "có task Debezium mồ côi, khởi động lại Connect"
  kill -TERM 1
  exit 1
fi
API=http://127.0.0.1:8083/connectors
names=$(curl -fsS "$API" | tr -d '[]" ' | tr ',' ' ')
bad=0
for name in $names; do # chưa đăng ký connector nào thì vẫn là khỏe
  if curl -fsS "$API/$name/status" | grep -q '"state":"FAILED"'; then
    echo "$name có phần FAILED, đang chạy lại"
    curl -fsS -o /dev/null -X POST "$API/$name/restart?includeTasks=true&onlyFailed=true" || true
    bad=1
  fi
done
exit "$bad"
