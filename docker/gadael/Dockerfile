FROM webinage/gadael:master-16

# Docker Hub only publishes the older Gadael image.  TEMAC evaluates Gadael
# 0.1.4, so overlay the signed npm release onto the working runtime image.
ARG GADAEL_VERSION=0.1.4
ARG GADAEL_TARBALL_SHA512=c9af9c485a52df32e3624e60eb021be84cd1b8c8d637b9f89fc7be0d1164cea62486d763543a2f618c7d71bba123d1508501eef6a13585a2d1c8662cfcd45d7d

USER root
WORKDIR /app

RUN set -eu; \
    curl -fsSL "https://registry.npmjs.org/gadael/-/gadael-${GADAEL_VERSION}.tgz" -o /tmp/gadael.tgz; \
    echo "${GADAEL_TARBALL_SHA512}  /tmp/gadael.tgz" | sha512sum -c -; \
    mkdir -p /tmp/gadael-source; \
    tar -xzf /tmp/gadael.tgz -C /tmp/gadael-source --strip-components=1; \
    cp -a /tmp/gadael-source/. /app/; \
    cp /app/config.docker.js /app/config.js; \
    rm -rf /tmp/gadael.tgz /tmp/gadael-source; \
    test "$(node -p "require('./package.json').version")" = "${GADAEL_VERSION}"

CMD ["node", "/app/app.js"]
