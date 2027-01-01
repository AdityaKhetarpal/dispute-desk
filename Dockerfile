FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml ./
COPY dispute_desk ./dispute_desk
RUN pip install --no-cache-dir .
COPY data ./data
COPY web ./web
RUN useradd --system desk
USER desk
ENV PORT=80
EXPOSE 80
CMD ["sh", "-c", "exec uvicorn dispute_desk.api:app --app-dir /app --host 0.0.0.0 --port ${PORT:-80}"]
