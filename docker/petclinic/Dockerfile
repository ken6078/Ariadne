# =========================================================================
# PetClinic with JaCoCo Coverage Agent
# =========================================================================
# Runs Spring PetClinic with JaCoCo in tcpserver mode (port 6300)
# and a lightweight Python HTTP adapter on port 8081 that serves
# coverage data in our standard format (compatible with aiguide framework).
# =========================================================================

FROM eclipse-temurin:17-jre-jammy

# Install Python for the coverage HTTP adapter + curl for healthcheck
RUN apt-get update && \
    apt-get install -y --no-install-recommends python3 python3-pip curl && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy JaCoCo agent + CLI
COPY jacoco-agent.jar /app/jacoco-agent.jar
COPY jacococli.jar /app/jacococli.jar

# Copy the PetClinic JAR
COPY spring-petclinic.jar /app/spring-petclinic.jar

# Copy class files for JaCoCo report generation
COPY classes/ /app/classes/

# Copy the coverage HTTP adapter
COPY coverage_adapter.py /app/coverage_adapter.py

# Copy entrypoint
COPY entrypoint.sh /app/entrypoint.sh
RUN chmod +x /app/entrypoint.sh

# PetClinic on 8080, JaCoCo TCP on 6300, Coverage adapter on 8081
EXPOSE 8080 6300 8081

ENTRYPOINT ["/app/entrypoint.sh"]
