FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends libcairo2 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY . /app
# Compile admin i18n catalogs (no GNU gettext in slim image).
RUN pip install --no-cache-dir polib \
    && python scripts/build_admin_locales.py \
    && pip uninstall -y polib
