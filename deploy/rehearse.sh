#!/bin/sh
# Disposable loopback Docker project only. Retain evidence and volumes on failure.
set -eu
: "${COMPOSE_PROJECT_NAME:?Set an isolated Compose project name}"
case "$COMPOSE_PROJECT_NAME" in medverify-ci|medverify-rehearsal-?*) ;; *) exit 2 ;; esac
out=${1:-rehearsal}
mkdir -p "$out"
test ! -e "$out/before.json"
timeout=${WAIT_SECONDS:-240}
image=${MEDVERIFY_IMAGE:-medverify:local}
export MEDVERIFY_IMAGE="$image" READ_ONLY=false
dc() { docker compose "$@"; }
api() { dc exec -T api "$@"; }
smoke() { api python -m tools.smoke http://127.0.0.1:8000 "$@"; }
start() { dc up --no-deps -d --wait --wait-timeout "$timeout" api worker; }
dc config --quiet
dc up -d --wait --wait-timeout "$timeout" db
docker image inspect "$image" --format '{{.Id}}' > "$out/image-id.txt"
dc run --rm --no-deps migrate
dc run --rm --no-deps migrate alembic upgrade head
dc run --rm --no-deps migrate alembic current > "$out/revision.txt"
grep -F '(head)' "$out/revision.txt"
start
for service in api worker; do
    test "$(dc exec -T "$service" id -u)" = 10001
    echo "$service runs as 10001"
done
smoke
api python -m review.verify --export /tmp/before.json
api cat /tmp/before.json > "$out/before.json"
export READ_ONLY=true
start
smoke --read-only
bad="$COMPOSE_PROJECT_NAME:broken"
# The candidate has the same filesystem but a deliberately failing API entry point.
printf 'FROM %s\nCMD ["sh", "-c", "exit 42"]\n' "$image" | docker build -t "$bad" -
begin=$(date +%s)
export MEDVERIFY_IMAGE="$bad"
dc up -d --no-deps api
candidate=$(dc ps --all --quiet api)
for i in 1 2 3 4 5; do
    test "$(docker inspect --format '{{.State.Status}}' "$candidate")" = exited && break
    sleep 2
done
test "$(docker inspect --format '{{.State.ExitCode}}' "$candidate")" = 42
echo 'Candidate exited with expected code 42'
export MEDVERIFY_IMAGE="$image"
start
test "$(docker inspect --format '{{.Image}}' "$(dc ps -q api)")" = "$(cat "$out/image-id.txt")"
smoke --read-only
echo "Recovered read-only API in $(($(date +%s) - begin)) seconds"
export READ_ONLY=false
start
smoke
api python -m review.verify --compare /dev/stdin < "$out/before.json" > "$out/after.json"
cat "$out/after.json"
dc ps --all
