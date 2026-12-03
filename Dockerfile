# Versi awal; multi-stage menyusul di Fase 4.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

WORKDIR /srv

COPY pyproject.toml ./
COPY app/ ./app/
COPY alembic.ini ./
COPY docker/ ./docker/

RUN pip install --no-cache-dir . \
    && chmod +x docker/entrypoint.sh \
    && useradd --create-home --uid 10001 cekdulu

# Semua versi model teks hasil `ml/train.py`: ml/model/versi/<versi>/{model.joblib,metrics.json}.
# Disalin setelah pip install supaya pergantian model tidak membuat ulang lapisan dependensi.
COPY ml/model/ ./ml/model/

USER cekdulu

EXPOSE 8000

CMD ["/srv/docker/entrypoint.sh"]
