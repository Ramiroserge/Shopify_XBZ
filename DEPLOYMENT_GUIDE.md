# 🚀 Deployment Guide - Resilient ETL Application

## Quick Start

### 1. Install Dependencies
```bash
pip install -r requirements.txt
```

### 2. Set Environment Variables
```bash
# Create .env file
echo "XBZ_API_TOKEN=your_token_here" > .env
echo "XBZ_CNPJ=your_cnpj_here" >> .env
echo "SHOPIFY_SHOP_DOMAIN=your_shop.myshopify.com" >> .env
echo "SHOPIFY_ACCESS_TOKEN=your_shopify_token" >> .env
echo "LOG_LEVEL=INFO" >> .env
```

### 3. Deploy to Fly.io
```bash
# Set secrets
fly secrets set XBZ_API_TOKEN=your_token_here
fly secrets set XBZ_CNPJ=your_cnpj_here
fly secrets set SHOPIFY_SHOP_DOMAIN=your_shop.myshopify.com
fly secrets set SHOPIFY_ACCESS_TOKEN=your_shopify_token

# Deploy
fly deploy

# Monitor
fly logs
```

## Health Monitoring

### Check Health Status
```bash
# Basic health check
curl https://your-app.fly.dev/health

# Detailed status
curl https://your-app.fly.dev/status
```

### Expected Health Response
```json
{
  "status": "healthy",
  "timestamp": "2024-01-01T12:00:00.000000",
  "checks": [
    {
      "name": "logs_directory",
      "status": "healthy",
      "message": "Logs directory accessible"
    },
    {
      "name": "data_directory", 
      "status": "healthy",
      "message": "Data directory accessible"
    }
  ]
}
```

## Monitoring Commands

```bash
# Application status
fly status -a xbz-shopify-etl

# Recent logs
fly logs -a xbz-shopify-etl

# SSH access for debugging
fly ssh console -a xbz-shopify-etl

# Scale machines
fly scale count 1 -a xbz-shopify-etl
```

## 🎯 The application now includes:

✅ **Automatic retries** for API failures  
✅ **Rate limiting handling** for both XBZ and Shopify APIs  
✅ **Connection pooling** for improved performance  
✅ **Health monitoring** with HTTP endpoints  
✅ **Docker health checks** with automatic restart  
✅ **Fly.io auto-restart** policies  
✅ **Comprehensive logging** for debugging  
✅ **Performance metrics** tracking  
✅ **Graceful error handling** throughout the pipeline  

Your application should now be much more resilient to temporary failures and will automatically restart if issues occur. The health monitoring will help you detect any persistent problems that need attention.
