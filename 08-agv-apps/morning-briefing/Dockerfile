FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY config.yaml briefing.py watchlist_catalog.py server.py ./
COPY templates ./templates
ENV CONFIG_PATH=/app/config.yaml
ENV OUTPUT_DIR=/app/dist
CMD ["python", "briefing.py"]
