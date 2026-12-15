# Một Dockerfile cho mọi service tự viết. SERVICE: thư mục trong services/; GROUP: nhóm phụ thuộc trong pyproject.toml.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /usr/local/bin/uv
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app PATH=/app/.venv/bin:$PATH UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1
ARG GROUP
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-default-groups --group "$GROUP" --no-cache
ARG SERVICE
COPY libs/day28 ./day28
COPY services/$SERVICE ./$SERVICE
USER 10001
