FROM golang:1.27.5-alpine@sha256:8a75a689dd0c842764e6df05ff6d8a06fd2c2824f3668352f747bef28e6b39fa AS gosu-build

ARG GOSU_COMMIT=29b939aa5bd4dc588af765b8248f6e39150d2565
ARG GOSU_SRC_SHA256=2b70da8a5480fafedc16bb1fc91b572f064d03df736cbd91a616af2f1b66ab51

RUN wget -qO /tmp/gosu.tar.gz "https://codeload.github.com/tianon/gosu/tar.gz/${GOSU_COMMIT}" && \
    echo "${GOSU_SRC_SHA256}  /tmp/gosu.tar.gz" | sha256sum -c - && \
    mkdir -p /tmp/gosu && \
    tar -xzf /tmp/gosu.tar.gz -C /tmp/gosu --strip-components=1 && \
    cd /tmp/gosu && \
    go mod download && \
    CGO_ENABLED=0 go build -trimpath -ldflags '-d -w' -buildvcs=false -o /out/gosu . && \
    /out/gosu --version

FROM postgres:18-alpine

RUN apk upgrade --no-cache busybox busybox-binsh ssl_client && \
    apk add --no-cache curl jq pgbackrest && \
    rm -f /usr/local/bin/gosu && \
    install -d -o postgres -g postgres -m 0750 /tmp/pgbackrest /var/log/pgbackrest /var/spool/pgbackrest /var/run/pitr

COPY --from=gosu-build --chmod=0755 /out/gosu /usr/local/bin/gosu
COPY --chmod=0755 pitr-env.sh pitr-runtime-config.sh pitr-entrypoint.sh pitr-scheduler.sh pgbackrest-archive-push.sh /usr/local/bin/
