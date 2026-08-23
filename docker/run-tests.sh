#!/bin/bash
# PlaywrightAuditor Docker Test Runner
# Builds and runs PlaywrightAuditor tests against Docker environment

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
DOCKER_DIR="$PROJECT_ROOT/docker"

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

echo -e "${YELLOW}=== PlaywrightAuditor Docker Test Suite ===${NC}"

# Check Docker installation
if ! command -v docker &> /dev/null; then
    echo -e "${RED}Error: Docker is not installed${NC}"
    exit 1
fi

# Check Docker Compose
if ! command -v docker-compose &> /dev/null; then
    echo -e "${RED}Error: Docker Compose is not installed${NC}"
    exit 1
fi

# Build images
echo -e "${YELLOW}Building Docker images...${NC}"
cd "$DOCKER_DIR"
docker-compose -f docker-compose.yaml build --no-cache

# Start services
echo -e "${YELLOW}Starting services...${NC}"
docker-compose -f docker-compose.yaml up -d

# Wait for services to be ready
echo -e "${YELLOW}Waiting for services to be ready...${NC}"
sleep 10

# Check Faveo is healthy
echo -e "${YELLOW}Checking Faveo application...${NC}"
if ! docker-compose -f docker-compose.yaml exec -T aiguide-faveo curl -f http://localhost/ > /dev/null 2>&1; then
    echo -e "${RED}Warning: Faveo application may not be ready${NC}"
fi

# Run tests
echo -e "${YELLOW}Running PlaywrightAuditor tests...${NC}"
docker-compose -f docker-compose.yaml exec -T aiguide-auditor \
    python -m unittest discover -s tests -p "test_playwright_auditor*.py" -v

TEST_RESULT=$?

# Clean up
echo -e "${YELLOW}Cleaning up...${NC}"
docker-compose -f docker-compose.yaml down

if [ $TEST_RESULT -eq 0 ]; then
    echo -e "${GREEN}Tests passed!${NC}"
else
    echo -e "${RED}Tests failed!${NC}"
    exit 1
fi
