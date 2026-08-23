# PlaywrightAuditor Docker Integration Tests

This directory contains Docker integration tests for PlaywrightAuditor against real Faveo application.

## Files

- **test_playwright_auditor_docker.py**: Integration test suite running against Docker containers
- **run-tests.sh**: Automated test execution script
- **docker-compose.yaml**: Service orchestration
- **Dockerfile.auditor**: Python container with Playwright

## Prerequisites

- Docker 20.10+
- Docker Compose 2.0+
- 4GB+ available RAM
- Ports 8000-3306 available

## Quick Start

### 1. Build and Start Services
```bash
cd docker/
docker-compose up -d
```

### 2. Verify Services
```bash
# Check Faveo is running
curl http://localhost:8000/login

# Check MySQL is responsive
docker-compose exec mysql mysql -uroot -proot -e "SELECT 1"

# Check Auditor container status
docker-compose ps
```

### 3. Run Tests
```bash
# Option A: Using run script
bash run-tests.sh

# Option B: Docker exec
docker-compose exec aiguide-auditor python -m unittest discover -s tests -p "test_playwright_auditor*.py" -v

# Option C: Direct container test
docker run --network aiguide-network \
  -e FAVEO_URL=http://aiguide-faveo:80 \
  -e PLAYWRIGHT_TIMEOUT_MS=5000 \
  aiguide-auditor python -m unittest tests.test_playwright_auditor_docker -v
```

### 4. View Logs
```bash
# All services
docker-compose logs -f

# Specific service
docker-compose logs -f aiguide-faveo
docker-compose logs -f mysql
docker-compose logs -f aiguide-auditor
```

### 5. Stop Services
```bash
docker-compose down
```

## Test Scenarios

The integration test suite covers:

1. **Page Load Detection**
   - Faveo login page loads successfully
   - Network responses captured correctly

2. **Form Detection**
   - Login form elements are visible
   - Elements are properly identified

3. **API Response Interception**
   - Network responses are captured
   - Request/response metadata preserved

4. **Error Detection**
   - Invalid credentials trigger error signals
   - Error messages properly classified

5. **Status Translation**
   - Page load success → PlanningStatus.SUCCESS
   - Invalid login → PlanningStatus.FAILED

6. **Timeout Handling**
   - Timeout detection works correctly
   - Error context generated for timeouts

7. **Error Context Generation**
   - Failure reason populated
   - Error label classification
   - Resource suggestions generated

## Environment Variables

Configure behavior via environment variables:

```bash
# Faveo URL
export FAVEO_URL=http://localhost:8000

# Playwright timeout (milliseconds)
export PLAYWRIGHT_TIMEOUT_MS=5000

# Browser headless mode
export PLAYWRIGHT_HEADLESS=true

# Debug mode (verbose logging)
export DEBUG=true
```

## Troubleshooting

### "Connection refused" on localhost:8000
```bash
# Check if Faveo container is running
docker-compose ps

# View Faveo logs
docker-compose logs aiguide-faveo

# Faveo needs setup time - wait 30-60 seconds after `docker-compose up`
```

### "Module not found" errors
```bash
# Rebuild container
docker-compose build --no-cache aiguide-auditor

# Check Python path
docker-compose exec aiguide-auditor python -c "import sys; print(sys.path)"
```

### Playwright browser crashes
```bash
# Increase Docker memory
docker-compose exec aiguide-auditor free -h

# Run with debug flags
docker-compose up -d
docker-compose exec aiguide-auditor python -m pdb tests/test_playwright_auditor_docker.py
```

### Network connectivity issues
```bash
# Inspect network
docker network inspect aiguide-network

# Test DNS resolution
docker-compose exec aiguide-auditor ping aiguide-faveo

# Test HTTP connectivity
docker-compose exec aiguide-auditor curl http://aiguide-faveo:80/login
```

## Performance Benchmarks

Expected execution times on modern hardware:

- Full integration suite: 30-60 seconds
- Single test: 5-10 seconds
- Page load: 2-5 seconds
- API response capture: 100-500ms

## Continuous Integration

For CI/CD pipelines:

```yaml
# GitHub Actions example
- name: Run PlaywrightAuditor Docker Tests
  run: |
    cd docker/
    bash run-tests.sh
    
# Jenkins example
stage('Integration Test') {
    steps {
        sh '''
            cd docker/
            bash run-tests.sh
        '''
    }
}
```

## Architecture

```
┌─────────────────────────────────────────┐
│     Docker Compose Network              │
│     (aiguide-network)                   │
├──────────┬──────────────┬───────────────┤
│          │              │               │
v          v              v               v
┌──────┐ ┌────────────┐ ┌─────┐ ┌────────────┐
│MySQL │ │ Faveo      │ │  ..  │ │ Auditor    │
│ 3306 │ │ 8000/80    │ │      │ │ Container  │
└──────┘ └────────────┘ └─────┘ └────────────┘
  DB      PHP/Apache    Services   Tests
```

## Integration Points

1. **Network Interception**: Auditor captures Faveo API responses
2. **Visual Scanning**: Auditor reads Faveo page HTML/text
3. **Status Detection**: Classifies Faveo actions as SUCCESS/FAILED/TIMEOUT
4. **Error Context**: Maps Faveo errors to resource suggestions

## Next Steps

- [ ] Test with real Faveo workflows (create tickets, update statuses)
- [ ] Add performance profiling
- [ ] Integrate with CI/CD pipeline
- [ ] Implement load testing scenarios
- [ ] Add Faveo-specific test fixtures

## Support

For issues or questions:
1. Check logs: `docker-compose logs`
2. Review test code: `tests/test_playwright_auditor_docker.py`
3. Check network: `docker network inspect aiguide-network`
4. Verify containers: `docker-compose ps -a`
