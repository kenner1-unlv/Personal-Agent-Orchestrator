FROM python:3.11-slim-trixie AS runtime
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client-17 \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir uv==0.12.7
WORKDIR /opt/pao
ARG PAO_SOURCE_REVISION=unreviewed
LABEL org.opencontainers.image.revision=$PAO_SOURCE_REVISION
ENV UV_PROJECT_ENVIRONMENT=/opt/pao-venv PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock ./
COPY pao ./pao
RUN uv sync --frozen --no-dev --no-editable
ENTRYPOINT ["/opt/pao-venv/bin/python", "-m", "pao.chat_runner"]

FROM runtime AS test
COPY tests ./tests
RUN uv sync --frozen --extra dev --no-editable
