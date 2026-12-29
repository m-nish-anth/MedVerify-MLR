FROM python:3.12.8-slim-bookworm@sha256:2199a62885a12290dc9c5be3ca0681d367576ab7bf037da120e564723292a2f0 AS deps
WORKDIR /srv
ENV UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
RUN python -m pip install --no-cache-dir uv==0.11.14
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --no-dev --no-install-project --no-cache

FROM python:3.12.8-slim-bookworm@sha256:2199a62885a12290dc9c5be3ca0681d367576ab7bf037da120e564723292a2f0
WORKDIR /srv
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/* \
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
CMD ["sh","-c","exec uvicorn app.api:app --host 0.0.0.0 --port \"$PORT\" --no-access-log"]
