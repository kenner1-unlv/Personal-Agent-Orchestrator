FROM public.ecr.aws/docker/library/python:3.11-slim-trixie@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34 AS runtime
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
# Build contexts can originate in an operator-owned mode-700 checkout. Only public code and
# dependencies belong in this image; private runtime mounts keep their restrictive host modes.
RUN chmod -R a+rX /opt/pao /opt/pao-venv
ENTRYPOINT ["/opt/pao-venv/bin/python", "-m", "pao.chat_runner"]

FROM runtime AS test
COPY tests ./tests
COPY scripts ./scripts
RUN uv sync --frozen --extra dev --no-editable
RUN chmod -R a+rX /opt/pao /opt/pao-venv
