FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN groupadd --gid 10001 jarvis && \
    useradd --uid 10001 --gid 10001 --shell /usr/sbin/nologin --create-home jarvis

COPY pyproject.toml ./
COPY src ./src
COPY alembic.ini ./

RUN pip install --upgrade pip==25.1.1 && \
    pip install .

USER jarvis

EXPOSE 8000

CMD ["uvicorn", "jarvis.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
