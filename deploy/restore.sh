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
printf '%s\n' "$target" > "$out/database.txt"

dc() { docker compose "$@"; }
db() { dc exec -T db "$@"; }
sql() { db psql -X -qAt -v ON_ERROR_STOP=1 -U migrator -d "$1"; }
counts() {
    sql "$1" <<'SQL'
BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT format('SELECT %L, count(*) FROM public.%I', tablename, tablename)
FROM pg_tables WHERE schemaname = 'public'
ORDER BY tablename COLLATE "C"
\gexec
COMMIT;
SQL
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
counts medverify > "$out/source.counts"
test -s "$out/source.counts"
db pg_dump -U migrator -Fc -d medverify > "$out/medverify.dump"
db createdb -U migrator -T template0 "$target"
db pg_restore -U migrator --single-transaction --exit-on-error -d "$target" < "$out/medverify.dump"
counts medverify > "$out/source-after.counts"
cmp "$out/source.counts" "$out/source-after.counts"
check_copy restored
echo "Restored $target with matching public table counts and A20 head"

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
