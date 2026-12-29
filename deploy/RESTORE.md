# Rehearse a database restore

Use an isolated loopback project with synthetic fixtures. From the repository root, keep the same shell and image for both rehearsals.

```sh
export COMPOSE_PROJECT_NAME=medverify-rehearsal-$(date +%s)
sh deploy/rehearse.sh proof1
sh deploy/restore.sh proof1
```

Leave the stack running and avoid other writes between the two commands. The restore script compares the current A20 head with `proof1/after.json` and checks the earlier checkpoint in `proof1/before.json`. It dumps the application database in PostgreSQL custom format, creates a fresh database from `template0` in the same cluster and restores in one transaction. The original database remains online.

The script compares every public table's row count and replays A20 through the application role. On the restored copy alone, it requests a downgrade to base and requires the initial migration's specific refusal. It checks revision `0001_workbench`, counts and replay again. Counts cannot detect arbitrary edits to other streams. This rehearsal relies on existing cluster roles and excludes the separate graph checkpoint database.

Keep `proof1/restore` private. It contains the dump, database name, replay results, counts, revisions and downgrade log. The restored database and original volumes remain available for inspection. For a retry, supply an unused output directory as a second argument, such as `sh deploy/restore.sh proof1 proof1/restore2`.
