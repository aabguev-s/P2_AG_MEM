FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    AGMEM_DB=/app/data/agmem.db \
    AGMEM_IMG_DIR=/app/data/imagenes \
    PORT=7860

# Hugging Face Spaces runs containers as non-root UID 1000
RUN useradd -m -u 1000 user

WORKDIR /app

COPY --chown=user:user requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=user:user ag_mem ./ag_mem
COPY --chown=user:user __init__.py .
COPY --chown=user:user entrypoint.sh .

RUN chmod +x entrypoint.sh \
    && mkdir -p /app/data/imagenes \
    && chown -R user:user /app/data

USER user

EXPOSE 7860

ENTRYPOINT ["./entrypoint.sh"]
