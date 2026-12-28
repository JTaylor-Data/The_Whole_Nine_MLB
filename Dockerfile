FROM python:3.11-slim

WORKDIR /app

# Install system deps needed by LightGBM and pyarrow
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# DB_PATH points at the Fly volume.
ENV DB_PATH=/data/mlb_data.db
# The site runs on Eastern time: in UTC "today" would turn into tomorrow at 8 PM, during the night's games.
ENV TZ=America/Toronto

EXPOSE 8010

COPY start.sh .
RUN chmod +x start.sh

# Run as a non-root user. /app is all this process needs to read; /data
# (the Fly volume) is mounted and permissioned at runtime.
RUN useradd --uid 1000 --create-home --shell /usr/sbin/nologin appuser \
    && chown -R appuser:appuser /app
USER appuser

CMD ["./start.sh"]
