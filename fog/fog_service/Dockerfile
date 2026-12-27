FROM python:3.11-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY service.py .

# Logs shown at once by "docker compose logs"; model cache and buffer in /data
ENV PYTHONUNBUFFERED=1 \
    DATA_DIR=/data

CMD ["python", "service.py"]
