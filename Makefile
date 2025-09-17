# Makefile for XBZ-Shopify ETL Project

.PHONY: help install dev-install test lint format clean docker-build docker-up docker-down setup-db

# Default target
help:
	@echo "Available commands:"
	@echo "  install       - Install production dependencies"
	@echo "  dev-install   - Install development dependencies"
	@echo "  test          - Run tests"
	@echo "  lint          - Run linting checks"
	@echo "  format        - Format code with black and isort"
	@echo "  clean         - Clean up temporary files"
	@echo "  docker-build  - Build Docker image"
	@echo "  docker-up     - Start Docker containers"
	@echo "  docker-down   - Stop Docker containers"
	@echo "  setup-db      - Initialize database"
	@echo "  logs          - View application logs"

# Installation
install:
	pip install -r requirements.txt

dev-install:
	pip install -r requirements.txt
	pip install -r requirements-dev.txt || echo "No dev requirements found"

# Testing
test:
	pytest tests/ -v --cov=src --cov-report=html --cov-report=term

test-unit:
	pytest tests/unit/ -v

test-integration:
	pytest tests/integration/ -v

# Code quality
lint:
	flake8 src/ tests/
	mypy src/
	black --check src/ tests/
	isort --check-only src/ tests/

format:
	black src/ tests/
	isort src/ tests/

# Cleanup
clean:
	find . -type f -name "*.pyc" -delete
	find . -type d -name "__pycache__" -delete
	find . -type d -name "*.egg-info" -exec rm -rf {} +
	rm -rf build/
	rm -rf dist/
	rm -rf .coverage
	rm -rf htmlcov/
	rm -rf .pytest_cache/

# Docker commands
docker-build:
	docker-compose build

docker-up:
	docker-compose up -d

docker-down:
	docker-compose down

docker-logs:
	docker-compose logs -f

# Database setup
setup-db:
	docker-compose up -d postgres
	sleep 10
	docker-compose exec postgres psql -U etl_user -d etl_db -f /docker-entrypoint-initdb.d/init-db.sql

# Development
dev-setup: dev-install
	cp env.example .env
	@echo "Please update .env file with your configuration"

# Monitoring
logs:
	docker-compose logs -f etl-app

# Backup
backup-db:
	docker-compose exec postgres pg_dump -U etl_user etl_db > backup_$(shell date +%Y%m%d_%H%M%S).sql

# Restore
restore-db:
	docker-compose exec -T postgres psql -U etl_user -d etl_db < $(BACKUP_FILE)

# Security
security-check:
	bandit -r src/
	safety check

# Documentation
docs:
	cd docs && make html

# All-in-one setup
setup: dev-setup docker-build docker-up setup-db
	@echo "Setup complete! Check logs with 'make logs'"

