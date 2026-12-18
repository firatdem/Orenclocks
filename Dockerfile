FROM python:3.12-slim AS base

LABEL org.opencontainers.image.licenses="Apache-2.0"
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000
WORKDIR /app
COPY requirements.txt ./
RUN python -m pip install --disable-pip-version-check --no-cache-dir -r requirements.txt
COPY LICENSE ./
COPY orenclocks/ orenclocks/
COPY migrations/ migrations/

FROM base AS test
COPY requirements-dev.txt ./
RUN python -m pip install --disable-pip-version-check --no-cache-dir -r requirements-dev.txt
COPY tests/ tests/
COPY ops/__init__.py ops/clock.py ops/test_operator.py ops/
USER 10001:10001
CMD ["python", "-m", "pytest", "-p", "no:cacheprovider", "-q"]

FROM base AS runtime
USER 10001:10001
EXPOSE 8000
CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:${PORT:-8000} --workers 2 --threads 4 'orenclocks:create_app()'"]
