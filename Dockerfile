FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY . /app
WORKDIR /app

RUN pip install --upgrade pip && pip install ".[web]"

EXPOSE 8765
CMD ["uvicorn", "inotion.web.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8765"]
