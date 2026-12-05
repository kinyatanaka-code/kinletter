# クラウド（Railway）で操作画面を動かす
FROM python:3.12-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends tzdata && rm -rf /var/lib/apt/lists/*
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    KINLETTER_DB_PATH=/data/kinletter.db KINLETTER_ROOT=/app TZ=Asia/Tokyo
COPY pyproject.toml ./
COPY kinletter ./kinletter
COPY fonts ./fonts
COPY settings.toml calibration.example.json ./
RUN pip install ".[web,ai]"
# Railway が PORT を渡す。スレッドで同時アクセスに対応（キューは SQLite 1ファイルなのでプロセスは1つ）
CMD gunicorn --workers 1 --threads 8 --timeout 120 --bind 0.0.0.0:${PORT:-8000} kinletter.web.wsgi:app
