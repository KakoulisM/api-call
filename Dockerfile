FROM python:3.11-slim

# Create app directory
WORKDIR /app

# Install system deps
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential gcc \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements and install
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Copy application
COPY . /app

# Use a non-root user
RUN useradd --create-home appuser && chown -R appuser:appuser /app
USER appuser

# Make entrypoint executable and default to running the full pipeline
USER root
RUN chmod +x /app/docker-entrypoint.sh
USER appuser
CMD ["/app/docker-entrypoint.sh"]
