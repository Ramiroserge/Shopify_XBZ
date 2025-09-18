# Use Python 3.11 slim image as base
FROM python:3.11-slim

# Set working directory
WORKDIR /app

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Install system dependencies
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        gcc \
        g++ \
        libpq-dev \
        curl \
    && rm -rf /var/lib/apt/lists/*

# Copy requirements first for better caching
COPY requirements.txt .

# Install Python dependencies
RUN pip install --no-cache-dir -r requirements.txt

# Copy project files
COPY . .

# Create necessary directories
RUN mkdir -p data/input data/output data/archive

# Create persistent volume directories and symlinks
# This allows config and logs to persist across deployments
RUN mkdir -p /app/persistent/config /app/persistent/logs \
    && ln -sf /app/persistent/config /app/config \
    && ln -sf /app/persistent/logs /app/logs

# Set permissions
RUN chmod +x scripts/*.sh 2>/dev/null || true

# Expose port (if needed for web interface)
EXPOSE 8000

# Default command - Load 5 products to Shopify for testing
CMD ["python", "main.py", "--shopify", "--limit", "5"]

