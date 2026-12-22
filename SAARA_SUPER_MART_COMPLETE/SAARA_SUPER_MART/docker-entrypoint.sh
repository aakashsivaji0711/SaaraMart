#!/bin/sh
set -eu

if [ ! -f /data/.initialized ]; then
    flask --app app init-db
    touch /data/.initialized
fi

exec "$@"
