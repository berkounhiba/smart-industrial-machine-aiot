# Cloud API (FastAPI). Build and run from cloud/, see README.md.
FROM python:3.11-slim

WORKDIR /app
COPY requirements.txt .
# scikit-learn: same version as the one that trained the model
RUN pip install --no-cache-dir -r requirements.txt "scikit-learn==1.9.1"

COPY . .

EXPOSE 8000
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
