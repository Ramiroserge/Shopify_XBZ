# Resilience Improvements for XBZ-Shopify ETL

This document outlines the comprehensive resilience improvements made to the XBZ-Shopify ETL application to ensure reliable operation on fly.io with automatic hourly execution.

## 🛡️ Overview of Improvements

The application has been enhanced with robust error handling, retry mechanisms, health monitoring, and automatic recovery features to handle:

- **Network connectivity issues** (temporary connection failures)
- **API rate limiting** (both XBZ and Shopify APIs)
- **Server errors** (5xx HTTP responses)
- **Docker container failures**
- **Fly.io platform issues**
- **Temporary resource unavailability**

## 📦 New Dependencies

Added to `requirements.txt`:
- **tenacity==8.2.3** - Advanced retry library with exponential backoff
- **urllib3==2.1.0** - Connection pooling and timeout control

## 🔧 Core Resilience Components

### 1. Resilience Utilities (`src/utils/resilience.py`)

**Key Features:**
- `@resilient_operation` decorator for automatic retries with exponential backoff
- `robust_requests_session()` for connection pooling and built-in retry logic
- Custom exceptions (`APIError`, `RateLimitError`) for proper error classification
- Circuit breaker pattern implementation
- Safe JSON response parsing
- Operation metrics logging

**Retry Strategy:**
- **Max attempts:** 3-5 (depending on operation criticality)
- **Backoff:** Exponential with jitter (1s to 30s)
- **Retriable errors:** Connection timeouts, 429/5xx HTTP codes, network issues
- **Non-retriable errors:** Authentication failures, malformed requests

### 2. Enhanced XBZ API Client (`src/xbz/xbz_client.py`)

**Improvements:**
- Robust session with connection pooling (5 connections, 10 max pool size)
- Automatic retry for transient failures (up to 5 attempts)
- Proper error classification and logging
- Rate limit handling with retry-after headers
- Connection testing functionality
- Detailed error logging without exposing credentials

**Timeout Configuration:**
- Connect timeout: 10 seconds
- Read timeout: 60 seconds

### 3. Enhanced Shopify API Client (`src/shopify/shopify_client.py`)

**Improvements:**
- GraphQL request retry mechanism (up to 4 attempts)
- Enhanced rate limiting detection and handling
- Connection pooling for improved performance
- Retriable vs non-retriable GraphQL error detection
- Improved error logging and debugging
- Automatic backoff on rate limits

**Timeout Configuration:**
- Connect timeout: 15 seconds
- Read timeout: 120 seconds (for large GraphQL operations)

### 4. Main ETL Pipeline (`main.py`)

**Improvements:**
- Comprehensive logging setup with multiple log files
- Health monitoring server for fly.io health checks
- Resilient operation wrappers for each major step
- Performance metrics logging
- Graceful error handling with proper exit codes
- Connection testing with retries

**Logging Structure:**
- `logs/etl_process.log` - Detailed operation logs
- `logs/etl_errors.log` - Error-only logs
- `logs/etl_performance.log` - Performance metrics

## 🐳 Docker Enhancements

### Health Checks
Added comprehensive health check script that verifies:
- Log directory accessibility
- Data directory structure
- File write permissions
- Application responsiveness

**Health Check Schedule:**
- Interval: 30 seconds
- Timeout: 10 seconds
- Start period: 60 seconds
- Retries: 3

### Dockerfile Improvements
- Added curl for health checks
- Created persistent logging structure
- Added health check script
- Improved error handling

## ✈️ Fly.io Configuration (`fly.toml`)

### Auto-Restart and Health Monitoring
```toml
[restart]
  policy = "always"

[vm]
  auto_destroy = false
  restart_policy = "always"

[http_service]
  auto_stop_machines = false
  auto_start_machines = true
  min_machines_running = 1
  max_machines_running = 2
```

### Health Checks
1. **HTTP Health Check** - `/health` endpoint every 30s
2. **Script Health Check** - Container health script every 60s

### Scheduling
- **Cron schedule:** `0 * * * *` (every hour)
- **Rolling deployment** strategy
- **Auto-rollback** enabled

## 🔍 Health Monitoring

### Health Server (`src/utils/health_server.py`)
Provides HTTP endpoints for monitoring:

- **GET /health** - Basic health status (200/503)
- **GET /status** - Detailed application status

**Health Checks:**
- Logs directory accessibility
- Data directory structure
- Recent log activity (within 2 hours)
- File system permissions

### Performance Monitoring
Automatic logging of:
- Operation duration
- Success/failure rates
- Error patterns
- Resource utilization

## 🚨 Error Handling Strategy

### Error Classification
1. **Retriable Errors:**
   - Network timeouts
   - Connection failures
   - HTTP 429 (rate limited)
   - HTTP 5xx (server errors)
   - Temporary API issues

2. **Non-Retriable Errors:**
   - Authentication failures (401, 403)
   - Malformed requests (400)
   - Missing resources (404)
   - Configuration errors

### Retry Logic
- **Exponential backoff:** 1s, 2s, 4s, 8s, 16s, 30s (max)
- **Jitter:** Randomization to prevent thundering herd
- **Rate limit handling:** Respect `Retry-After` headers
- **Circuit breaker:** Temporary failure prevention

## 📊 Monitoring and Alerting

### Log Files for Monitoring
1. **Process Logs:** `logs/etl_process.log`
   - Detailed operation flow
   - API call results
   - Performance metrics

2. **Error Logs:** `logs/etl_errors.log`
   - All error events
   - Stack traces
   - Failure patterns

3. **Performance Logs:** `logs/etl_performance.log`
   - Operation timing
   - Success/failure counts
   - CSV format for analysis

### Key Metrics to Monitor
- ETL success rate
- API response times
- Error frequencies
- Health check status
- Resource utilization

## 🔧 Configuration

### Environment Variables
```bash
# Required
XBZ_API_TOKEN=your_xbz_token
XBZ_CNPJ=your_cnpj
SHOPIFY_SHOP_DOMAIN=your_shop.myshopify.com
SHOPIFY_ACCESS_TOKEN=your_access_token

# Optional
LOG_LEVEL=INFO
ENV=production
PYTHONUNBUFFERED=1
```

### Fly.io Secrets
```bash
fly secrets set XBZ_API_TOKEN=your_token
fly secrets set XBZ_CNPJ=your_cnpj
fly secrets set SHOPIFY_SHOP_DOMAIN=your_shop.myshopify.com
fly secrets set SHOPIFY_ACCESS_TOKEN=your_token
```

## 🚀 Deployment

### Deploy to Fly.io
```bash
# Deploy with new resilience features
fly deploy

# Monitor application logs
fly logs

# Check health status
curl https://your-app.fly.dev/health
```

### Testing Resilience
```bash
# Test with limited products
fly ssh console
python main.py --shopify --limit 5

# Monitor during execution
fly status
```

## 📈 Expected Improvements

### Reliability
- **99%+ uptime** with automatic restart and health monitoring
- **Resilient to network issues** with exponential backoff
- **Graceful API failure handling** with proper error classification

### Performance
- **Connection pooling** reduces overhead
- **Parallel retry attempts** optimize recovery time
- **Smart rate limiting** prevents API throttling

### Observability
- **Comprehensive logging** for debugging
- **Performance metrics** for optimization
- **Health monitoring** for proactive alerts

## 🛠️ Troubleshooting

### Common Issues and Solutions

1. **API Rate Limiting**
   - Automatic retry with `Retry-After` headers
   - Exponential backoff prevents further rate limiting
   - Log monitoring shows rate limit patterns

2. **Network Connectivity**
   - Connection pooling with automatic retry
   - Circuit breaker prevents cascade failures
   - Health checks detect and restart on persistent issues

3. **Docker Container Issues**
   - Health checks trigger automatic restart
   - Persistent volume preserves logs across restarts
   - Graceful shutdown handling

4. **Fly.io Platform Issues**
   - Multiple availability zones
   - Auto-restart on machine failures
   - Rolling deployment with health verification

### Monitoring Commands
```bash
# Check application status
fly status

# View recent logs
fly logs -a xbz-shopify-etl

# Access health endpoint
curl https://xbz-shopify-etl.fly.dev/health

# SSH into container for debugging
fly ssh console
```

## 📚 Additional Resources

- [Tenacity Documentation](https://tenacity.readthedocs.io/)
- [Fly.io Health Checks](https://fly.io/docs/reference/configuration/#http_service-checks)
- [Docker Health Checks](https://docs.docker.com/engine/reference/builder/#healthcheck)
- [Shopify GraphQL API](https://shopify.dev/api/admin-graphql)

---

These improvements ensure your XBZ-Shopify ETL application will run reliably every hour on fly.io, automatically handling temporary failures and providing comprehensive monitoring for debugging any persistent issues.
