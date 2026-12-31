# Stage 1: Build React frontend
FROM node:22-alpine AS frontend-build
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Stage 2: Python + Waitress unified server
FROM python:3.12-slim
WORKDIR /app

COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

COPY run.py ./run.py
COPY backend/ ./backend/
COPY database/ ./database/
COPY --from=frontend-build /app/frontend/dist ./frontend/dist

ENV DB_BACKEND=sqlite \
    SQLITE_PATH=/app/backend/data/biogas.db \
    ENABLE_HTTPS=false \
    SIMULATE=true \
    PORT=10000 \
    PYTHONUNBUFFERED=1

EXPOSE 10000

CMD ["python", "-u", "run.py"]
