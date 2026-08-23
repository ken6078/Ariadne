# PlaywrightAuditor Docker Quick Reference

## Quick Start (30 seconds)

```bash
cd docker/
make up            # Start all services
make test          # Run all tests
make down          # Stop services
```

## Command Reference

### Building & Running

| Command | Purpose |
|---------|---------|
| `make build` | Build Docker images |
| `make up` | Start all services |
| `make down` | Stop all services |
| `make restart` | Restart all services |
| `make rebuild` | Clean rebuild all |

### Testing

| Command | Purpose |
|---------|---------|
| `make test` | Run all tests (unit + docker) |
| `make test-unit` | Run unit tests only |
| `make test-docker` | Run Docker integration tests |
| `make test-integration` | Run all integration tests |
| `make bench` | Run benchmarks |

### Monitoring

| Command | Purpose |
|---------|---------|
| `make ps` | Show running containers |
| `make logs` | View all logs |
| `make logs-faveo` | View Faveo logs |
| `make logs-mysql` | View MySQL logs |
| `make logs-auditor` | View Auditor logs |
| `make health` | Check service health |

### Development

| Command | Purpose |
|---------|---------|
| `make shell-auditor` | Open shell in Auditor |
| `make debug` | Run in debug mode |
| `make validate` | Validate environment |
| `make clean` | Clean up containers |
| `make clean-all` | Remove everything |

## Environment Configurations

### Production (default)

```bash
cd docker/
docker-compose up -d
```

### Development

```bash
cd docker/
docker-compose -f docker-compose.yaml -f docker-compose.dev.yaml up
```

**Features:**
- Debug logging enabled
- Source code volume mounted
- Ports 9000, 5678 exposed for debugging
- Interactive shell available

**Usage:**
```bash
docker-compose exec aiguide-auditor /bin/bash
# Inside container: python -m pdb tests/test_playwright_auditor.py
```

### Testing

```bash
cd docker/
docker-compose -f docker-compose.yaml -f docker-compose.test.yaml up
```

**Features:**
- Optimized for CI/CD
- Headless browser mode
- Automatic test execution
- Shorter timeouts
- Minimal logging

## Common Tasks

### 1. Start Fresh Environment
```bash
make clean          # Remove old containers
make build          # Rebuild images
make up             # Start services
make health         # Check status
```

### 2. Run Tests
```bash
make test           # All tests
# Output:
# Unit Tests: 28/28 ✓
# Integration Tests: 12/12 ✓
# Total: 40/40 PASSED
```

### 3. Debug a Test
```bash
make up                              # Start services
docker-compose exec aiguide-auditor /bin/bash
# In container:
python -m pdb tests/test_playwright_auditor_docker.py
```

### 4. View Live Logs
```bash
# Terminal 1: View all logs
make logs

# Terminal 2: Run test
docker-compose exec aiguide-auditor python -m unittest tests.test_playwright_auditor_docker

# Terminal 3: Check MySQL
make logs-mysql
```

### 5. Access Services Directly

**Faveo Web UI:**
```
http://localhost:8000/login
```

**MySQL CLI:**
```bash
docker-compose exec mysql mysql -uroot -proot
```

**Python REPL:**
```bash
docker-compose exec aiguide-auditor python3
```

### 6. Run Specific Test
```bash
docker-compose exec aiguide-auditor python -m unittest \
  tests.test_playwright_auditor_docker.PlaywrightAuditorDockerTests.test_auditor_detects_page_load_success -v
```

### 7. Check Network Connectivity
```bash
# From Auditor container
docker-compose exec aiguide-auditor bash
ping aiguide-faveo
curl http://aiguide-faveo:80/login
```

### 8. Inspect Database
```bash
docker-compose exec mysql mysql -uroot -proot
mysql> show databases;
mysql> use aiguide_faveo;
mysql> show tables;
```

### 9. Export Logs
```bash
mkdir -p logs
docker-compose logs > logs/all.log
docker-compose logs aiguide-faveo > logs/faveo.log
docker-compose logs mysql > logs/mysql.log
docker-compose logs aiguide-auditor > logs/auditor.log
tar czf logs.tar.gz logs/
```

### 10. Performance Profiling
```bash
# Measure test execution time
make bench

# Profile code execution
docker-compose exec aiguide-auditor python -m cProfile \
  -s cumulative tests/test_playwright_auditor.py
```

## Troubleshooting

### Services won't start
```bash
# Check Docker daemon
docker ps

# Check available disk space
df -h

# Rebuild without cache
make rebuild
```

### Tests timeout
```bash
# Increase timeout
docker-compose -f docker-compose.yaml -f docker-compose.dev.yaml up
# Edit docker-compose.dev.yaml:
# PLAYWRIGHT_TIMEOUT_MS: "15000"  # Increase from 5000

make down
make up
```

### Memory issues
```bash
# Check Docker resource limits
docker stats

# Increase Docker memory allocation in Docker Desktop settings
# Or limit to specific containers:
docker update --memory 2g aiguide-faveo
docker update --memory 1g mysql
docker update --memory 512m aiguide-auditor
```

### Database connection errors
```bash
# Wait longer for MySQL startup
sleep 5 && docker-compose exec mysql mysql -uroot -proot -e "SELECT 1"

# Check MySQL logs
make logs-mysql

# Manually restart MySQL
docker-compose restart mysql
```

### Port already in use
```bash
# Check which process uses port 8000
lsof -i :8000

# Or change port in docker-compose.yaml:
# ports:
#   - "8002:80"  # Use 8002 instead
```

## Architecture

```
┌─────────────────────────────────────────────────────┐
│                Docker Network                       │
│              (aiguide-network, bridge)              │
├──────────────┬────────────────┬─────────────────────┤
│              │                │                     │
v              v                v                     v
┌────────┐  ┌─────────────┐  ┌────────┐  ┌──────────────┐
│ MySQL  │  │  Faveo      │  │  ...   │  │ Auditor      │
│        │  │  (PHP 8.2)  │  │        │  │ (Python 3.11)│
│ :3306  │  │  :8000/443  │  │        │  │ :5678        │
└────────┘  └─────────────┘  └────────┘  └──────────────┘
  DB         PHP/Apache      Services      Tests & Monitoring
```

## Environment Variables

### Auditor Container

```bash
FAVEO_URL              # Base URL of Faveo (http://aiguide-faveo)
PLAYWRIGHT_TIMEOUT_MS  # Timeout in ms (5000)
PLAYWRIGHT_HEADLESS    # Run headless (true)
DEBUG                  # Enable debug logging (false)
PYTHONUNBUFFERED       # Unbuffered output (1)
```

### Example Override

```bash
docker-compose exec aiguide-auditor bash -c \
  "FAVEO_URL=http://production-faveo:8000 \
   PLAYWRIGHT_TIMEOUT_MS=10000 \
   python -m unittest tests.test_playwright_auditor_docker -v"
```

## Performance Benchmarks

Expected performance on modern hardware:

| Operation | Time |
|-----------|------|
| Build images | 2-5 min |
| Start services | 30-60 sec |
| Unit tests (28) | 5-10 sec |
| Integration tests | 30-60 sec |
| Full test suite | 1-2 min |
| Single test | 3-10 sec |

## CI/CD Integration

### GitHub Actions

```bash
# Automatically runs on:
# - Push to main/develop
# - Pull requests
# - Daily schedule (2 AM UTC)

# View results in: Actions tab
```

### Jenkins

```groovy
stage('Test') {
    steps {
        dir('docker') {
            sh 'docker-compose -f docker-compose.yaml -f docker-compose.test.yaml up --abort-on-container-exit'
        }
    }
}
```

### GitLab CI

```yaml
test_playwright_auditor:
  image: docker:latest
  services:
    - docker:dind
  script:
    - cd docker/
    - docker-compose up --abort-on-container-exit
```

## Additional Resources

- [PlaywrightAuditor Documentation](./README.md)
- [Docker Compose Reference](./DOCKER_TESTS_README.md)
- [Test Examples](../examples/playwright_auditor_example.py)
- [GitHub Workflows](./.github/workflows/playwright-auditor-tests.yml)

## Getting Help

```bash
# Show all available commands
make help

# Validate environment
make validate

# Show configuration info
make info

# Check logs for errors
make logs | grep ERROR
```

## Version Information

- **Docker**: 20.10+
- **Docker Compose**: 2.0+
- **Python**: 3.11
- **Playwright**: Latest
- **Faveo**: From aiguide_crawler
- **MySQL**: 8.0
- **PHP**: 8.2

## License

See LICENSE file in project root.
