# Use Python 3.11 slim image as base
FROM python:3.11-slim

# Set working directory
WORKDIR /app

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/app/src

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

# Create health check script
RUN echo '#!/bin/bash\n\
# Health check script for XBZ ETL application\n\
\n\
# Check if logs directory is writable\n\
if ! [ -w "/app/logs" ]; then\n\
    echo "Logs directory not writable"\n\
    exit 1\n\
fi\n\
\n\
# Check if we can create a test file\n\
if ! touch /app/logs/health_check_test 2>/dev/null; then\n\
    echo "Cannot write to logs directory"\n\
    exit 1\n\
fi\n\
rm -f /app/logs/health_check_test\n\
\n\
# Check if required directories exist\n\
if ! [ -d "/app/data/output" ]; then\n\
    echo "Required data directories missing"\n\
    exit 1\n\
fi\n\
\n\
echo "Health check passed"\n\
exit 0' > /app/healthcheck.sh && chmod +x /app/healthcheck.sh

# Add health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=60s --retries=3 \
    CMD /app/healthcheck.sh

# Expose port (if needed for web interface)
EXPOSE 8000

# Default command - Load 5 products to Shopify for testing
CMD ["python", "main.py", "--shopify", "--limit", "5"]

