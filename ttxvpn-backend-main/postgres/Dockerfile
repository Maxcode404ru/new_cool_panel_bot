FROM postgres:18-alpine

RUN apk add --no-cache curl jq pgbackrest \
    && install -d -o postgres -g postgres -m 0750 /tmp/pgbackrest /var/log/pgbackrest /var/spool/pgbackrest /var/run/pitr

COPY --chmod=0755 pitr-env.sh pitr-runtime-config.sh pitr-entrypoint.sh pitr-scheduler.sh pgbackrest-archive-push.sh /usr/local/bin/
