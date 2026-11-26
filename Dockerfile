FROM python:3.12-slim AS builder

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv

RUN pip install uv

WORKDIR /build
# Dependencies only: this layer stays cached until uv.lock changes.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project --no-dev


FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

RUN groupadd --system app && useradd --system --gid app --home-dir /srv app

WORKDIR /srv
COPY --from=builder /opt/venv /opt/venv
COPY pyproject.toml alembic.ini ./
COPY migrations ./migrations
COPY app ./app
COPY tools ./tools

USER app

EXPOSE 8000
CMD ["uvicorn", "app.api.main:app", "--host", "0.0.0.0", "--port", "8000"]


FROM runtime AS test

USER root
ENV UV_PROJECT_ENVIRONMENT=/opt/venv
COPY --from=builder /usr/local/bin/uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
# dev group is installed on top of the existing venv from the same uv.lock.
RUN uv sync --frozen --no-install-project --group dev
COPY tests ./tests
USER app

CMD ["pytest", "-v", "-p", "no:cacheprovider"]
