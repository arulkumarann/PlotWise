# Build from the repo root:  docker build -f backend/Dockerfile -t plotwise-backend .
FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv
COPY backend/requirements.txt backend/requirements.txt
RUN pip install -r backend/requirements.txt && playwright install --with-deps chromium
COPY backend backend
WORKDIR /srv/backend
# Data (SQLite db, downloaded ECs) lives in a volume. Point DATABASE_URL at Postgres/Supabase to leave SQLite.
ENV DATA_DIR=/data DATABASE_URL=sqlite:////data/plotwise.db
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/api/health')"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
