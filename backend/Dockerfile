FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    AUTH_DATABASE_PATH=/data/accounts.sqlite3 \
    AUTH_SECRET_PATH=/data/jwt.key \
    AUTH_ORIOKS_KEY_PATH=/data/orioks.key

WORKDIR /app/backend
COPY requirements-local.txt ./
RUN pip install --no-cache-dir -r requirements-local.txt

RUN groupadd --gid 10001 planner \
    && useradd --uid 10001 --gid planner --no-create-home planner \
    && mkdir /data \
    && chown planner:planner /data

COPY app ./app
COPY tools/import_container_data.py ./tools/import_container_data.py
USER planner

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
    CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3).read()"]
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
