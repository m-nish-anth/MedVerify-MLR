#!/bin/sh
# Run immediately after rehearse.sh on the same idle, disposable loopback project.
set -eu
umask 077
: "${COMPOSE_PROJECT_NAME:?Set the isolated rehearsal project name}"
case "$COMPOSE_PROJECT_NAME" in
    medverify-ci|medverify-rehearsal-?*) ;;
    *) echo "Expected a disposable rehearsal project" >&2; exit 2 ;;
esac
proof=${1:-rehearsal}
test -s "$proof/before.json"
test -s "$proof/after.json"
out=${2:-"$proof/restore"}
mkdir "$out"
target="restore_$(date -u +%Y%m%d%H%M%S)_$$"
graph="${target}_graphs"
printf '%s\n' "$target" "$graph" > "$out/database.txt"

dc() { docker compose "$@"; }
db() { dc exec -T db "$@"; }
sql() { db psql -X -qAt -v ON_ERROR_STOP=1 -U migrator -d "$1"; }
counts() {
    sql "$1" <<'SQL'
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
-- Small synthetic rehearsal only. Include sorted row digests and duplicate rows.
SELECT format($query$
 SELECT %L, count(*),
 encode(sha256(convert_to(coalesce(string_agg(h, '' ORDER BY h COLLATE "C"), ''), 'UTF8')), 'hex')
 FROM (SELECT encode(sha256(convert_to(to_jsonb(t)::text, 'UTF8')), 'hex') AS h
       FROM public.%I AS t) AS hashes
$query$, tablename, tablename)
FROM pg_tables WHERE schemaname = 'public'
ORDER BY tablename COLLATE "C"
\gexec
COMMIT;
SQL
}
paired() {
    # Match the thread namespace in app.worker.sync_review. This fixture produces
    # only pending interrupts. Do not treat a missing checkpoint as an empty queue.
    sql "$1" > "$out/$3.reviews" <<'SQL' || return 1
SELECT encode(sha256(convert_to(tenant_id || ':' || run_id || ':' || review_id, 'UTF8')), 'hex') COLLATE "C"
FROM review ORDER BY 1;
SQL
    sql "$2" > "$out/$3.threads" <<'SQL' || return 1
SELECT DISTINCT encode(sha256(convert_to(thread_id, 'UTF8')), 'hex') COLLATE "C"
FROM checkpoints ORDER BY 1;
SQL
    test -s "$out/$3.reviews" || return 1
    cmp "$out/$3.reviews" "$out/$3.threads"
}
replay() {
    dc exec -T -e "DATABASE_URL=postgresql+psycopg://medverify_app:local_training@db/$1" \
        api python -m review.verify --compare /dev/stdin < "$proof/before.json"
}
check_copy() {
    counts "$target" > "$out/$1.counts"
    cmp "$out/source.counts" "$out/$1.counts"
    replay "$target" > "$out/$1.json"
    cmp "$proof/after.json" "$out/$1.json"
    printf 'SELECT version_num FROM alembic_version;\n' | sql "$target" > "$out/$1.revision"
    grep -qx '0001_workbench' "$out/$1.revision"
}

# Check the earlier external checkpoint and the exact head after rollback.
replay medverify > "$out/source.json"
cmp "$proof/after.json" "$out/source.json"
dc stop api
attempt=0
while :; do
    busy=$(printf "%s\n" "SELECT (SELECT count(*) FROM job WHERE status <> 'FINISHED') +
        (SELECT count(*) FROM outbox WHERE topic = 'resume' AND delivered_at IS NULL);" | sql medverify)
    if test "$busy" = 0 && paired medverify checkpoints drain; then break; fi
    attempt=$((attempt+1))
    if test "$attempt" -ge 15; then echo 'Worker did not drain' >&2; exit 1; fi
    sleep 2
done
dc stop worker
echo "Quiesced API and worker for $target"
paired medverify checkpoints source
counts medverify > "$out/source.counts"
counts checkpoints > "$out/source.graph"
test -s "$out/source.counts"
test -s "$out/source.graph"
db pg_dump -U migrator -Fc -d medverify > "$out/medverify.dump"
db pg_dump -U migrator -Fc -d checkpoints > "$out/checkpoints.dump"
counts medverify > "$out/source-after.counts"
counts checkpoints > "$out/source-after.graph"
cmp "$out/source.counts" "$out/source-after.counts"
cmp "$out/source.graph" "$out/source-after.graph"
cp "$proof/after.json" "$out/head.json"
(cd "$out" && sha256sum database.txt head.json source.counts source.graph medverify.dump checkpoints.dump > pair.sha256)
(cd "$out" && sha256sum -c pair.sha256)
db createdb -U migrator -T template0 "$target"
db createdb -U migrator -T template0 -O graph_owner "$graph"
printf 'REVOKE CONNECT ON DATABASE "%s" FROM PUBLIC;\n' "$graph" | sql "$graph"
db pg_restore -U migrator --single-transaction --exit-on-error -d "$target" < "$out/medverify.dump"
db pg_restore -U migrator --single-transaction --exit-on-error -d "$graph" < "$out/checkpoints.dump"
counts "$graph" > "$out/restored.graph"
cmp "$out/source.graph" "$out/restored.graph"
paired "$target" "$graph" restored
cmp "$out/source.threads" "$out/restored.threads"
echo "Matched $(wc -l < "$out/restored.threads") review threads across the restored databases"
# Only the original, isolated training stack is restarted. No client is
# redirected to a partially restored copy.
# The migration ran as disposable one-off containers during rehearse.sh.
# Honor the existing schema without requiring a persistent migrate service.
dc up -d --no-deps --wait --wait-timeout "${WAIT_SECONDS:-240}" worker api
check_copy restored
echo "Restored $target and $graph with matching public row digests and A20 head"

# Both Alembic connection settings point exclusively at the new copy.
url="postgresql+psycopg://migrator:local_admin@db/$target"
if dc exec -T -e "DATABASE_URL=$url" -e "MIGRATION_DATABASE_URL=$url" \
    api alembic downgrade base > "$out/downgrade.log" 2>&1; then
    echo "Unexpected downgrade on $target" >&2
    exit 1
fi
grep -F 'RuntimeError: The initial schema contains audit history.' "$out/downgrade.log"
check_copy refused
echo "Downgrade refused. Revision, row counts and A20 history preserved on $target"
cat "$out/refused.json"
