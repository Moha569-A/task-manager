FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# Install deps first for layer caching.
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

COPY . .

EXPOSE 8000

# TASKFLOW_SECRET is required when TASKFLOW_ENV=production (fail-fast by design):
#   docker run -e TASKFLOW_ENV=production -e TASKFLOW_SECRET=$(openssl rand -hex 32) -p 8000:8000 taskflow
CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
