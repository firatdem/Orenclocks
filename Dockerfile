# Build the existing privilege-drop helper with a patched Go standard library.
# Only its executable and license go into the database image.
FROM golang:1.27.5-alpine@sha256:8a75a689dd0c842764e6df05ff6d8a06fd2c2824f3668352f747bef28e6b39fa AS gosu
WORKDIR /src
ADD --checksum=sha256:207a2045e890d3ca3326027c5f585733085960b401a49dbc00e3bb628c054cf8 https://codeload.github.com/tianon/gosu/tar.gz/refs/tags/1.20 /src/gosu.tar.gz
RUN tar xzf gosu.tar.gz --strip-components=1 && \
    CGO_ENABLED=0 go build -mod=readonly -trimpath -o /gosu .

# Retain the PostgreSQL major version and Debian family on existing volumes.
FROM postgres:17-bookworm@sha256:b05ed042e6779f57c6a9b67eb475035c254a7ac8b6dfb1280491aa5bd83da3b8 AS database
COPY --from=gosu /gosu /usr/local/bin/gosu
COPY --from=gosu /src/LICENSE /usr/local/share/doc/gosu/LICENSE
RUN set -eu; gosu postgres true; apt-get update; \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends --only-upgrade \
      libpam-modules libpam-modules-bin libpam-runtime libpam0g login passwd zlib1g; \
    rm -rf /var/lib/apt/lists/*
COPY LICENSE NOTICE /usr/local/share/doc/orenclocks/
# PostgreSQL reads this as its own user, even when the checkout used umask 077.
# The script only references a runtime variable. No secret is copied into the image.
COPY --chmod=0444 ops/init.sql /docker-entrypoint-initdb.d/01-init.sql

FROM python:3.12-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS base
RUN set -eu; apt-get update; \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends --only-upgrade \
      libc-bin libc6 libssl3t64 libzstd1 login.defs openssl openssl-provider-legacy passwd; \
    rm -rf /var/lib/apt/lists/*

LABEL org.opencontainers.image.licenses="Apache-2.0"
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000
WORKDIR /app
COPY requirements.txt ./
RUN python -m pip install --disable-pip-version-check --no-cache-dir -r requirements.txt
COPY LICENSE NOTICE ./
COPY orenclocks/ orenclocks/
COPY migrations/ migrations/
RUN chmod -R a+rX orenclocks migrations

FROM base AS test
COPY requirements-dev.txt ./
RUN python -m pip install --disable-pip-version-check --no-cache-dir -r requirements-dev.txt
COPY tests/ tests/
COPY ops/__init__.py ops/clock.py ops/test_operator.py ops/
RUN chmod -R a+rX tests ops
USER 10001:10001
CMD ["python", "-m", "pytest", "-p", "no:cacheprovider", "-q"]

FROM base AS runtime
USER 10001:10001
EXPOSE 8000
CMD ["sh", "-c", "exec gunicorn --bind 0.0.0.0:${PORT:-8000} --workers 2 --threads 4 'orenclocks.runtime:serve()'"]
