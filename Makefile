.PHONY: help build up down logs test test-unit test-integration test-docker clean rebuild restart

# Colors
RED := \033[0;31m
GREEN := \033[0;32m
YELLOW := \033[1;33m
NC := \033[0m # No Color

# Directories
DOCKER_DIR := docker
PROJECT_ROOT := $(shell pwd)
PYTHON := python3
PIP := pip3

.SILENT: help
help:
	@echo -e "$(YELLOW)PlaywrightAuditor Docker Management$(NC)"
	@echo ""
	@echo -e "$(GREEN)Building & Deployment:$(NC)"
	@echo "  make build              - Build Docker images"
	@echo "  make up                 - Start all services"
	@echo "  make down               - Stop all services"
	@echo "  make restart            - Restart all services"
	@echo "  make rebuild            - Clean rebuild (down + build + up)"
	@echo ""
	@echo -e "$(GREEN)Testing:$(NC)"
	@echo "  make test               - Run all tests (unit + docker integration)"
	@echo "  make test-unit          - Run unit tests only"
	@echo "  make test-integration   - Run Docker integration tests"
	@echo "  make test-docker        - Run tests inside Docker"
	@echo ""
	@echo -e "$(GREEN)Monitoring:$(NC)"
	@echo "  make logs               - View all service logs"
	@echo "  make logs-faveo         - View Faveo logs"
	@echo "  make logs-mysql         - View MySQL logs"
	@echo "  make logs-auditor       - View Auditor logs"
	@echo "  make ps                 - Show running containers"
	@echo "  make shell-auditor      - Open shell in Auditor container"
	@echo ""
	@echo -e "$(GREEN)Maintenance:$(NC)"
	@echo "  make clean              - Remove containers and volumes"
	@echo "  make clean-all          - Remove everything including images"
	@echo "  make health             - Check service health"
	@echo "  make requirements        - Install Python requirements"
	@echo ""

.PHONY: build
build:
	@echo -e "$(YELLOW)Building Docker images...$(NC)"
	cd $(DOCKER_DIR) && docker-compose build --no-cache

.PHONY: up
up:
	@echo -e "$(YELLOW)Starting services...$(NC)"
	cd $(DOCKER_DIR) && docker-compose up -d
	@echo -e "$(GREEN)Services started$(NC)"
	@echo -e "$(YELLOW)Waiting for services to be ready...$(NC)"
	sleep 10
	@make health

.PHONY: down
down:
	@echo -e "$(YELLOW)Stopping services...$(NC)"
	cd $(DOCKER_DIR) && docker-compose down
	@echo -e "$(GREEN)Services stopped$(NC)"

.PHONY: restart
restart: down up
	@echo -e "$(GREEN)Services restarted$(NC)"

.PHONY: rebuild
rebuild: down build up
	@echo -e "$(GREEN)Full rebuild complete$(NC)"

.PHONY: ps
ps:
	@echo -e "$(YELLOW)Running containers:$(NC)"
	cd $(DOCKER_DIR) && docker-compose ps

.PHONY: health
health:
	@echo -e "$(YELLOW)Checking service health...$(NC)"
	@echo -n "Faveo: "
	@if curl -sf http://localhost:8000/ > /dev/null 2>&1; then \
		echo -e "$(GREEN)✓$(NC)"; \
	else \
		echo -e "$(RED)✗$(NC)"; \
	fi
	@echo -n "MySQL: "
	@if cd $(DOCKER_DIR) && docker-compose exec -T mysql mysql -uroot -proot -e "SELECT 1" > /dev/null 2>&1; then \
		echo -e "$(GREEN)✓$(NC)"; \
	else \
		echo -e "$(RED)✗$(NC)"; \
	fi
	@echo "Network: $(GREEN)✓$(NC)"

.PHONY: logs
logs:
	cd $(DOCKER_DIR) && docker-compose logs -f

.PHONY: logs-faveo
logs-faveo:
	cd $(DOCKER_DIR) && docker-compose logs -f aiguide-faveo

.PHONY: logs-mysql
logs-mysql:
	cd $(DOCKER_DIR) && docker-compose logs -f mysql

.PHONY: logs-auditor
logs-auditor:
	cd $(DOCKER_DIR) && docker-compose logs -f aiguide-auditor

.PHONY: shell-auditor
shell-auditor:
	cd $(DOCKER_DIR) && docker-compose exec aiguide-auditor /bin/bash

.PHONY: requirements
requirements:
	@echo -e "$(YELLOW)Installing Python requirements...$(NC)"
	$(PIP) install -r requirements.txt
	$(PIP) install playwright
	playwright install chromium

.PHONY: test-unit
test-unit:
	@echo -e "$(YELLOW)Running unit tests...$(NC)"
	$(PYTHON) -m unittest discover -s tests -p "test_playwright_auditor.py" -v

.PHONY: test-docker
test-docker: up
	@echo -e "$(YELLOW)Running Docker integration tests...$(NC)"
	cd $(DOCKER_DIR) && docker-compose exec -T aiguide-auditor \
		python -m unittest discover -s tests -p "test_playwright_auditor_docker.py" -v
	@echo -e "$(GREEN)Tests complete$(NC)"

.PHONY: test-integration
test-integration: up
	@echo -e "$(YELLOW)Running all Docker integration tests...$(NC)"
	cd $(DOCKER_DIR) && docker-compose exec -T aiguide-auditor \
		python -m unittest discover -s tests -p "test_playwright_auditor*.py" -v

.PHONY: test
test: test-unit test-docker
	@echo -e "$(GREEN)All tests complete$(NC)"

.PHONY: clean
clean: down
	@echo -e "$(YELLOW)Cleaning containers and volumes...$(NC)"
	cd $(DOCKER_DIR) && docker-compose down -v
	rm -rf log_files/*
	rm -rf __pycache__
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	@echo -e "$(GREEN)Cleanup complete$(NC)"

.PHONY: clean-all
clean-all: clean
	@echo -e "$(YELLOW)Removing all Docker images and volumes...$(NC)"
	cd $(DOCKER_DIR) && docker-compose down --rmi all -v
	docker rmi $$(docker images -q 'aiguide*') 2>/dev/null || true
	@echo -e "$(GREEN)Full cleanup complete$(NC)"

.PHONY: validate
validate:
	@echo -e "$(YELLOW)Validating setup...$(NC)"
	@echo -n "Docker: "
	@if command -v docker &> /dev/null; then echo -e "$(GREEN)✓$(NC)"; else echo -e "$(RED)✗$(NC)"; fi
	@echo -n "Docker Compose: "
	@if command -v docker-compose &> /dev/null; then echo -e "$(GREEN)✓$(NC)"; else echo -e "$(RED)✗$(NC)"; fi
	@echo -n "Python 3: "
	@if command -v python3 &> /dev/null; then echo -e "$(GREEN)✓$(NC)"; else echo -e "$(RED)✗$(NC)"; fi
	@echo -n "Git: "
	@if command -v git &> /dev/null; then echo -e "$(GREEN)✓$(NC)"; else echo -e "$(RED)✗$(NC)"; fi
	@echo -e "$(GREEN)Setup validation complete$(NC)"

.PHONY: info
info:
	@echo -e "$(YELLOW)PlaywrightAuditor Configuration$(NC)"
	@echo ""
	@echo "Project: $$(pwd)"
	@echo "Docker Dir: $(DOCKER_DIR)"
	@echo ""
	@cd $(DOCKER_DIR) && echo "Services configured:" && \
		docker-compose config --services
	@echo ""
	@echo -e "$(YELLOW)Quick commands:$(NC)"
	@echo "  make up              # Start environment"
	@echo "  make test            # Run all tests"
	@echo "  make logs            # View logs"
	@echo "  make down            # Stop environment"

.PHONY: debug
debug:
	@echo -e "$(YELLOW)Running in debug mode...$(NC)"
	cd $(DOCKER_DIR) && DEBUG=true docker-compose up

.PHONY: bench
bench: up
	@echo -e "$(YELLOW)Running benchmarks...$(NC)"
	cd $(DOCKER_DIR) && time docker-compose exec -T aiguide-auditor \
		python -m unittest discover -s tests -p "test_playwright_auditor*.py"
	@echo -e "$(GREEN)Benchmark complete$(NC)"

default: help
