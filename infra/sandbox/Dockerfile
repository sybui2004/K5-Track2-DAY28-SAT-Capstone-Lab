# Image cố định để chạy mã lạ. Không có pip, không có thư viện ngoài.
FROM python:3.12-slim
RUN python -m pip uninstall -y pip && rm -rf /root/.cache
USER 65534:65534
WORKDIR /tmp
