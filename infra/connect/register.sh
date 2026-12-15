#!/bin/sh
# Đăng ký (hoặc cập nhật) connector. PUT nên chạy lại bao nhiêu lần cũng được.
set -eu
URL=http://connect:8083/connectors/day28-postgres
i=0
until curl -fsS -o /dev/null http://connect:8083/connectors; do
  i=$((i + 1)); [ "$i" -lt 60 ] || { echo "Kafka Connect không trả lời" >&2; exit 1; }
  sleep 3
done
curl -fsS -o /dev/null -X PUT -H 'content-type: application/json' --data @/config/connector.json "$URL/config"
i=0
while [ "$i" -lt 60 ]; do
  status=$(curl -fsS "$URL/status" 2>/dev/null || true)
  if [ "$(printf '%s' "$status" | grep -o '"state":"RUNNING"' | wc -l)" -ge 2 ]; then
    echo "connector day28-postgres: RUNNING"
    exit 0
  fi
  i=$((i + 1)); sleep 2
done
echo "connector chưa chạy: $status" >&2
exit 1
