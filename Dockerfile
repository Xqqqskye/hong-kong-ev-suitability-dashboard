FROM python:3.11-slim
WORKDIR /app
COPY backend ./backend
COPY frontend ./frontend
COPY data ./data
COPY stats.json ./stats.json
EXPOSE 8000
CMD ["python", "-m", "backend.app", "--host", "0.0.0.0"]
