# Home Assistant local app. /data is the app's persistent volume and is included in HA backups.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    STUDIO_DATA=/data \
    STUDIO_HOST=0.0.0.0 \
    STUDIO_LIBRARY=/share/twinkly-studio/library \
    STUDIO_SEED=/app/library
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY studio ./studio
COPY library ./library
CMD ["python", "-m", "studio.server"]
