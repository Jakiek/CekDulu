# Tahap builder: membuat virtualenv berisi dependensi dan paket CekDulu. Alat build tidak ikut ke image akhir.
FROM python:3.12-slim AS builder

ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /build

# Virtualenv tanpa pip: pip sistem (dari base image) yang memasang paket ke dalamnya,
# jadi tidak ada salinan pip kedua di image akhir.
RUN python -m venv --without-pip /opt/venv

COPY pyproject.toml ./
COPY app/ ./app/
RUN python -m pip --python /opt/venv/bin/python install .

# Tahap akhir: hanya virtualenv hasil builder dan kode yang dibutuhkan saat aplikasi berjalan.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH=/opt/venv/bin:$PATH

RUN useradd --create-home --uid 10001 cekdulu

WORKDIR /srv

COPY --from=builder /opt/venv /opt/venv
COPY app/ ./app/
COPY alembic.ini ./
COPY docker/ ./docker/
RUN chmod +x docker/entrypoint.sh

# Semua versi model teks hasil `ml/train.py`: ml/model/versi/<versi>/{model.joblib,metrics.json}.
# Disalin paling akhir supaya pergantian model tidak membuat ulang lapisan lain.
COPY ml/model/ ./ml/model/

USER cekdulu

EXPOSE 8000

CMD ["/srv/docker/entrypoint.sh"]
