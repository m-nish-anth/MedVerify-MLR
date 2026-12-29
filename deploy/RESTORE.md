# Rehearse a database restore

Use an isolated loopback project with synthetic fixtures. From the repository root, keep the same shell and image for both rehearsals.

```sh
export COMPOSE_PROJECT_NAME=medverify-rehearsal-$(date +%s)
sh deploy/rehearse.sh proof1
sh deploy/restore.sh proof1
```

Leave the stack running and exclude other clients. The restore script checks the A20 head against `proof1/after.json` and the earlier checkpoint in `proof1/before.json`. It stops the API first, waits for the worker to finish jobs and pending resumes, compares the review and checkpoint thread sets and stops the worker. This exercise intentionally interrupts the isolated training stack.

The two custom-format dumps share one run ID, A20 head and checksum manifest. The script checks sorted row digests and counts on every public table in both databases before and after dumping. It restores into two fresh databases from `template0` in the same cluster, one transaction per database, and verifies the checkpoint contents and corresponding review thread IDs. It restarts the original services without redirecting them. The application role replays A20 on the copy. A downgrade to base on the application copy must produce the initial migration's specific refusal. The script rechecks revision `0001_workbench`, row digests and history.

This drill relies on existing cluster roles and a small, idle training dataset. It cannot provide a cross-database transaction or protect against an outside writer. If a step fails, retain both copies, keep writes blocked and inspect service status with `docker compose ps --all`. Read [recovery guidance](../docs/OPERATIONS.md#coordinated-backup-and-recovery) before resuming.

Keep `proof1/restore` private. It contains both dumps, names, recovery manifest, thread digests, replay results, content summaries, revisions and downgrade log. The restored databases and original volumes remain available for inspection. For a retry on the same idle stack, restore its original service state first and use an unused output directory, such as `sh deploy/restore.sh proof1 proof1/restore2`.
