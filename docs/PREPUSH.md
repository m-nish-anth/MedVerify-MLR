# Local publication check

Run from the root of a full clone after staging and again after the final commit or tag.
Use a trusted [Gitleaks 8.30.1 release](https://github.com/gitleaks/gitleaks/releases/tag/v8.30.1),
verified against the published digest. This Windows checkout uses the x64 ZIP with SHA-256
`d29144deff3a68aa93ced33dddf84b7fdc26070add4aa0f4513094c8332afc4e`.
The executable lives in the ignored tools directory. Omit the flag if installed on PATH.

```powershell
uv run --no-sync python -m tools.prepush --gitleaks tmp/check5/tools/gitleaks.exe
uv run --no-sync python -m evals.verify_evidence
```

Require both commands to succeed. The first is a local check and never publishes anything.
It checks ignore rules, paths in every commit reachable from all local refs and HEAD,
staged content, tracked worktree files and nonignored untracked files. It rejects unexpected
binaries, files over 5,000,000 bytes, dumps, traces, models, private paths and credential patterns.
Gitleaks scans deduplicated UTF-8 contents and commit and tag messages on stdin with its
default rules. Findings and command output stay in memory. Missing tools, shallow clones,
links, submodules and unhandled scan errors block release. A worktree diagnostic uses
the first 12 SHA-256 hex digits of the UTF-8 Git path. A Git diagnostic uses the blob ID.

## Reviewed exceptions

[The exception file](../tools/prepush_allowlist.json) binds each exception to a path and SHA-256.
File hashes cover the eight compressed public labels, Inter font, synthetic screenshots,
release PDFs, videos and the disposable role bootstrap SQL. Only `docs/demo.mp4` exceeds
the threshold, at 5,625,262 and 6,154,222 bytes in the checkpoint 4 history and
6,726,021 bytes for the reviewed checkpoint 5 walkthrough.
Exact line hashes cover local development and CI examples, a mock token and the public
tokenizer checksum flagged by Gitleaks in four revisions. Never reuse these fixtures in production.

Review changed media visually and inspect metadata before appending its hash under the
same path. Preserve prior hashes for history. Line hashes exclude the LF terminator.
Investigate new findings privately and rotate exposed credentials. Do not paste values
into reports. Review Git author and tag identities separately before publication.
The gate does not inspect ignored worktree contents, unreachable objects, metadata identities
or pixels. Passing does not establish the absence of sensitive data or a hosted CI result.
