# syntax=docker/dockerfile:1
FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# لایهٔ جدا: تا وقتی pyproject و وابستگی‌های سورس عوض نشده، کش pip استفاده می‌شود
COPY pyproject.toml README.md /app/
COPY src /app/src

RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --upgrade "pip<26" && \
    pip install ".[web]"

EXPOSE 8765
CMD ["uvicorn", "inotion.web.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8765"]
