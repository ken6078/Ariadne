#!/bin/bash
# =========================================================================
# PetClinic + JaCoCo Entrypoint
# =========================================================================
set -e

echo "[entrypoint] Starting PetClinic with JaCoCo agent..."
echo "[entrypoint] JaCoCo output=tcpserver on port 6300"

# Start PetClinic with JaCoCo agent in tcpserver mode
# - output=tcpserver: JaCoCo listens for dump requests on TCP port 6300
# - address=*: accept connections from any host
# - includes=org.springframework.samples.*: only instrument PetClinic code
java \
  -javaagent:/app/jacoco-agent.jar=output=tcpserver,port=6300,address=*,includes=org.springframework.samples.* \
  -jar /app/spring-petclinic.jar \
  --server.port=8080 &

PET_PID=$!
echo "[entrypoint] PetClinic PID: $PET_PID"

# Wait for PetClinic to start
echo "[entrypoint] Waiting for PetClinic to be ready..."
for i in $(seq 1 120); do
  if curl -sf -o /dev/null http://localhost:8080; then
    echo "[entrypoint] PetClinic ready after ${i}s"
    break
  fi
  sleep 1
done

# Start coverage HTTP adapter (maps JaCoCo TCP → HTTP REST API)
echo "[entrypoint] Starting coverage HTTP adapter on port 8081..."
python3 /app/coverage_adapter.py &
ADAPTER_PID=$!
echo "[entrypoint] Coverage adapter PID: $ADAPTER_PID"

# Wait for either to exit
wait $PET_PID
EXIT_CODE=$?
echo "[entrypoint] PetClinic exited with code $EXIT_CODE"

# Dump final coverage before shutting down
java -jar /app/jacococli.jar dump --address localhost --port 6300 --destfile /app/jacoco-final.exec 2>/dev/null || true

kill $ADAPTER_PID 2>/dev/null || true
exit $EXIT_CODE
