FROM tomcat:8.5-jdk8-temurin

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 curl \
    && rm -rf /var/lib/apt/lists/*

RUN rm -rf /usr/local/tomcat/webapps/*

COPY docker/petclinic/jacoco-agent.jar /opt/jacoco/jacoco-agent.jar
COPY docker/petclinic/jacococli.jar /usr/local/CoverageServer/jacococli.jar
COPY docker/jacoco_http_adapter.py /usr/local/CoverageServer/app.py
COPY AUTZIPS/extracted/agilefant/agilefant.war /tmp/agilefant.war
COPY docker/agilefant/start.sh /usr/local/bin/agilefant-start.sh

RUN mkdir -p /usr/local/tomcat/webapps/agilefant \
    && cd /usr/local/tomcat/webapps/agilefant \
    && jar xf /tmp/agilefant.war \
    && rm /tmp/agilefant.war \
    && python3 -c "from pathlib import Path; p = Path('/usr/local/tomcat/webapps/agilefant/WEB-INF/agilefant.conf'); t = p.read_text(encoding='utf-8'); t = t.replace('jdbc:mysql://localhost/agilefant?relaxAutoCommit=true&autoReconnect=true&useUnicode=true&characterEncoding=utf-8&autoReconnectForPools=true', 'jdbc:mysql://agilefant-db:3306/agilefant?relaxAutoCommit=true&autoReconnect=true&useUnicode=true&characterEncoding=utf-8&autoReconnectForPools=true'); p.write_text(t, encoding='utf-8')" \
    && sed -i 's|agilefant.url=https://your.host/agilefant|agilefant.url=http://localhost:3204/agilefant|g' /usr/local/tomcat/webapps/agilefant/WEB-INF/configuration.properties \
    && chmod +x /usr/local/bin/agilefant-start.sh

ENV CATALINA_OPTS="-javaagent:/opt/jacoco/jacoco-agent.jar=output=tcpserver,address=*,port=9527,append=false -Djava.awt.headless=true"
ENV JACOCO_CLI=/usr/local/CoverageServer/jacococli.jar
ENV JACOCO_HOST=127.0.0.1
ENV JACOCO_PORT=9527
ENV CLASS_FILES=/usr/local/tomcat/webapps/agilefant/WEB-INF/classes
ENV ADAPTER_PORT=6969

EXPOSE 8080 6969

CMD ["/usr/local/bin/agilefant-start.sh"]
