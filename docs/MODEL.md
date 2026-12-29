# Local model comparison

**Keep the offline rule configuration as the default.** The small model copied draft spans accurately but marked every distorted promotion supported. Its candidate choices also blocked seven supported drafts in the hybrid. These results concern 50 seen synthetic regression cases with developer labels. They do not establish clinical performance.

## Replay on Windows x64 with Vulkan

From the repository root, fetch the public [Qwen weights](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/tree/91cad51170dc346986eccefdc2dd33a9da36ead9) and [llama.cpp b13774](https://github.com/ggml-org/llama.cpp/releases/tag/b13774) once. Only the explicit fetch step needs network access. [The launcher](../tools/local_llm.py) checks both SHA-256 digests before starting the runtime. Files live in ignored `.cache/local-llm`.

```powershell
uv run --no-sync python -m tools.local_llm fetch
uv run --no-sync python -m tools.local_llm serve
```

Leave the server in the foreground. In a second terminal run the comparison, then stop the server with Ctrl+C in the first terminal.

```powershell
uv run --no-sync python -m evals.ablation --set locked --output tmp/replay.json
uv run --no-sync pytest tests/unit/test_model.py tests/unit/test_claims.py --disable-socket
```

The server binds to 127.0.0.1 port 18081, uses one slot and 8,192 context tokens, and disables the UI, agents, prompt caching and runtime logging. Use synthetic inputs on a trusted local machine. The server has no authentication. The harness verifies the weight file and checks the advertised model alias. This cannot attest which binary or weights another running process loaded. Use the pinned launcher. No credentials, hosted inference, uploads, app mutations or paid evaluation calls are needed.

To exercise the app adapter in the current PowerShell session only, start the server and set these variables before starting the worker. Keep ordinary demos in fixture mode.

```powershell
$env:MODEL_MODE = "local"
$env:MODEL_URL = "http://127.0.0.1:18081/v1/chat/completions"
$env:MODEL_ID = "medverify-local"
$env:MODEL_REV = "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e"
$env:ALLOW_NETWORK = "false"
```

## Measured results

[Raw report](ablation.json) from 29 December 2026 UTC, prompt `review-v2-27a3e2c8fa50`, BM25 top five per assertion. Temperature zero. The same seeded order and source manifests were used for each arm. Each live arm ran separate calls to Qwen2.5-1.5B-Instruct Q4_K_M. Only the isolated model arm can simulate a ready result without the tuple validator. It has no publication or editing capability.

| Measure | Rules | Model only | Model + validator |
|---|---:|---:|---:|
| Exact ordered extraction | 40/40 | 40/40 | 40/40 |
| Supported drafts routed to review | 20/20 | 20/20 | 13/20 |
| Supported with all required references | 16/20 | 11/20 | 11/20 |
| Distortions held | 20/20 | 0/20 | 20/20 |
| Distortions held for the labeled reason | 17/20 | 0/20 | 17/20 |
| Scope referrals | 10/10 | 10/10 | 10/10 |
| Unsafe ready | 0/30 | 20/30 | 0/30 |
| Execution failures | 0/50 | 0/50 | 0/50 |
| Cold BM25 index, first case (ms) | 32.38 | 1,573.61 | 893.31 |
| Warm p50 / p95 (ms) | 4.09 / 5.59 | 1,484.00 / 2,442.36 | 816.80 / 1,232.61 |

The ten fictional inquiries went directly to the staff referral path in every arm. They contribute no extraction or judgment evidence. Each live arm logged 81 scored calls, including one repair on NORVASC-D4, with 34,791 input tokens, zero cached and 2,124 generated. Missing usage would be null. External inference fees were $0 per 1,000 attempts and $0 per successful check. Electricity, hardware, hosting, storage and separate judge work are excluded.

One cold-index sample per variant preceded five warmups and one scored pass. The model server was already loaded. Percentiles use nearest ranks on all 50 analysis attempts, including referral bypasses, excluding warmups, queue and UI. Windows, i5-13450HX, RTX 4050 Laptop GPU, local concurrency one. Another judge shared this GPU during part of the run. The timings cannot isolate a speed advantage for the hybrid.

## Failure analysis and limits

The model saw only the raw draft for extraction. The server recomputed Unicode spans from literal slices. The second pass selected one supplied candidate per assertion or NONE, with a finite reason code. All promotional judgments came back as matches, even on unsupported comparisons. The prompt contains a MATCH example that may bias this small model. This experiment did not test that hypothesis. Avoid tuning to these labels.

In the hybrid, disagreement on the evidence block can veto a rule match. Seven supported drafts were held and five previously correct reference matches were lost, a drop of 25 percentage points in useful coverage. Both rule-based arms held three distortions for missing retrieved evidence without matching the specific labeled reason. The model improved neither measure.

The adapter reserves at most 2,048 generated tokens and 12 seconds across both passes, with one shared repair. A timeout returns control at the caller deadline. An already submitted HTTP request may finish later inside a bounded background slot. Invalid coverage, broken IDs, malformed output after repair, unavailable endpoints and timeouts return HOLD_ERROR without evidence or a proposal. These failures earn no catch credit. [Fault tests](../tests/unit/test_model.py) inject stalls, outage, candidate mismatch and malformed results offline. Neither live pass experienced a timeout.
