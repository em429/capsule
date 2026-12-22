#!/bin/sh
# The app runs as the user capsule. The volume is mounted owned by root, and files written
# over `fly ssh` are root's too, so each start hands it over before dropping privileges.
set -e
if [ "$(id -u)" = 0 ]; then
  chown -R capsule:capsule "${DATA_DIR:-/data}"
  export HOME=/home/capsule
  exec setpriv --reuid=capsule --regid=capsule --init-groups "$@"
fi
exec "$@"
