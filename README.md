# XBZ-Shopify ETL Automation

A robust ETL (Extract, Transform, Load) automation system for synchronizing data between XBZ and Shopify platforms.

## 🚀 Features

- **Automated Data Synchronization**: Seamlessly sync products, orders, and customers between XBZ and Shopify
- **Real-time Processing**: Handle data updates in real-time with webhook support
- **Error Handling**: Comprehensive error handling and retry mechanisms
- **Monitoring**: Built-in logging, monitoring, and alerting capabilities
- **Scalable Architecture**: Docker-based deployment with PostgreSQL and Redis
- **Data Validation**: Robust data validation and transformation pipelines
- **Security**: Secure API key management and data encryption

## 📁 Project Structure

```
python-project/
├── src/                    # Source code
│   ├── xbz/               # XBZ API integration
│   ├── shopify/           # Shopify API integration
│   ├── etl/               # ETL pipeline logic
│   ├── utils/             # Utility functions
│   └── models/            # Data models
├── data/                  # Data storage
│   ├── input/             # Input data files
│   ├── output/            # Processed data files
│   └── archive/           # Archived data
├── config/                # Configuration files
├── tests/                 # Test files
├── docs/                  # Documentation
├── logs/                  # Application logs
├── scripts/               # Utility scripts
├── docker-compose.yml     # Docker services configuration
├── Dockerfile            # Docker image definition
├── requirements.txt      # Python dependencies
├── Makefile             # Build and deployment commands
└── README.md            # This file
```

## 🛠️ Prerequisites

- Docker and Docker Compose
- Python 3.11+ (for local development)
- PostgreSQL 15+
- Redis 7+

## 🚀 Quick Start

### 1. Clone and Setup

```bash
git clone <repository-url>
cd python-project
```

### 2. Environment Configuration

```bash
# Copy environment template
cp env.example .env

# Edit configuration
nano .env
```

Update the following variables in `.env`:
- XBZ API credentials
- Shopify API credentials
- Database connection details
- Redis configuration

### 3. Docker Deployment

```bash
# Build and start all services
make docker-build
make docker-up

# Initialize database
make setup-db

# View logs
make logs
```

### 4. Local Development

```bash
# Install dependencies
make dev-install

# Run tests
make test

# Format code
make format

# Run linting
make lint
```

## 📊 Data Flow

```mermaid
graph TD
    A[XBZ API] --> B[Extract Layer]
    C[Shopify API] --> B
    B --> D[Transform Layer]
    D --> E[Load Layer]
    E --> F[PostgreSQL]
    E --> G[Shopify API]
    H[Webhooks] --> I[Real-time Sync]
    I --> D
```

## 🔧 Configuration

### Environment Variables

Key configuration variables in `.env`:

```bash
# XBZ Configuration
XBZ_API_URL=https://api.xbz.com
XBZ_API_KEY=your_api_key
XBZ_API_SECRET=your_api_secret

# Shopify Configuration
SHOPIFY_SHOP_DOMAIN=your-shop.myshopify.com
SHOPIFY_ACCESS_TOKEN=your_access_token

# Database
DATABASE_URL=postgresql://user:pass@localhost:5432/etl_db

# Redis
REDIS_URL=redis://localhost:6379/0
```

### Data Mapping

The system supports configurable data mapping between XBZ and Shopify:

- **Products**: ID, name, description, price, SKU, inventory
- **Orders**: ID, customer email, total price, currency, status
- **Customers**: ID, email, name, phone

## 🧪 Testing

```bash
# Run all tests
make test

# Run unit tests only
make test-unit

# Run integration tests
make test-integration

# Generate coverage report
pytest --cov=src --cov-report=html
```

## 📈 Monitoring

### Logs
- Application logs: `logs/etl.log`
- Docker logs: `make logs`
- Database logs: Available in PostgreSQL container

### Metrics
- Grafana dashboard: http://localhost:3000
- Default credentials: admin/admin

### Health Checks
- Application health: `/health`
- Database health: `/health/db`
- Redis health: `/health/redis`

## 🔒 Security

- API keys stored in environment variables
- Database connections encrypted
- JWT-based authentication for API endpoints
- Input validation and sanitization
- Rate limiting for API calls

## 🚀 Deployment

### Production Deployment

1. **Environment Setup**:
   ```bash
   # Set production environment
   export ENV=production
   export DEBUG=False
   ```

2. **Database Migration**:
   ```bash
   make setup-db
   ```

3. **Start Services**:
   ```bash
   docker-compose -f docker-compose.prod.yml up -d
   ```

### Scaling

- **Horizontal Scaling**: Use multiple ETL worker containers
- **Database Scaling**: Configure PostgreSQL read replicas
- **Caching**: Redis cluster for distributed caching

## 📚 API Documentation

### ETL Endpoints

- `POST /api/v1/sync/products` - Sync products
- `POST /api/v1/sync/orders` - Sync orders
- `POST /api/v1/sync/customers` - Sync customers
- `GET /api/v1/status` - Get sync status
- `GET /api/v1/health` - Health check

### Webhook Endpoints

- `POST /webhooks/xbz` - XBZ webhook handler
- `POST /webhooks/shopify` - Shopify webhook handler

## 🐛 Troubleshooting

### Common Issues

1. **Database Connection Failed**:
   - Check PostgreSQL container status
   - Verify database credentials
   - Ensure database is initialized

2. **API Authentication Failed**:
   - Verify API keys in `.env`
   - Check API endpoint URLs
   - Ensure proper permissions

3. **Sync Failures**:
   - Check logs for error details
   - Verify data mapping configuration
   - Check API rate limits

### Debug Mode

```bash
# Enable debug logging
export LOG_LEVEL=DEBUG
export DEBUG=True

# Run with verbose output
python -m src.main --verbose
```

## 🤝 Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Add tests for new functionality
5. Run the test suite
6. Submit a pull request

## 📄 License

This project is licensed under the MIT License - see the LICENSE file for details.

## 🆘 Support

For support and questions:
- Create an issue in the repository
- Check the documentation in `docs/`
- Review logs for error details

## 🔄 Changelog

### v1.0.0
- Initial release
- Basic ETL functionality
- Docker support
- PostgreSQL and Redis integration
- Webhook support
- Monitoring and logging

