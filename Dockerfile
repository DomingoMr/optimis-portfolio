FROM python:3.13-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHON_DOTENV_DISABLED=1 \
    PYTHONPATH=/opt/optimis/app

WORKDIR /opt/optimis

# Runtime C++ para las wheels de OR-Tools; no instalar compiladores ni toolchains.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libstdc++6 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt constraints-validated.txt ./
RUN python -m pip install --no-cache-dir --upgrade pip==26.2 \
    && python -m pip install --no-cache-dir --only-binary=:all: \
       -r requirements.txt -c constraints-validated.txt \
    && python -m pip check

# .dockerignore permite únicamente código, migraciones y fuentes del PDF.
# No se copian configuración privada, datasets, Git ni entornos locales.
COPY app/ ./app/
COPY alembic/ ./alembic/
COPY scripts/container_entrypoint.py /usr/local/bin/optimis-entrypoint.py

USER 10001:10001
EXPOSE 8000

ENTRYPOINT ["python", "/usr/local/bin/optimis-entrypoint.py"]
CMD ["python", "-m", "uvicorn", "app.server:app", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers", "--no-access-log"]
