ARG PYTHON_BASE=python:3.12.16-slim-trixie@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76
FROM ${PYTHON_BASE} AS deps
WORKDIR /srv
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy UV_HTTP_TIMEOUT=120
RUN python -m pip install --no-cache-dir --disable-pip-version-check uv==0.11.14
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-cache --python /usr/local/bin/python

FROM ${PYTHON_BASE}
WORKDIR /srv
RUN sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get -o Acquire::Retries=3 update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 medverify && install -d -o medverify -g medverify /srv/.data
COPY --from=deps /srv/.venv /srv/.venv
COPY app app
COPY review review
COPY engine engine
COPY evals evals
COPY sources sources
COPY tools tools
COPY prompts prompts
COPY migrations migrations
COPY alembic.ini .
ENV PATH="/srv/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=8000
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=8s --start-period=45s --retries=5 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ['PORT'] + '/health/ready', timeout=5)"
CMD ["sh","-c","exec uvicorn app.api:app --host 0.0.0.0 --port \"$PORT\" --no-access-log"]
