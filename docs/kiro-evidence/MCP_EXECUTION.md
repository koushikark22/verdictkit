# Native MCP execution

The final November 27 session recorded eight generic `tool_call` wrappers. The supplied owner extraction identifies the four tool names in wrapper arguments and correlates each call identifier with exactly one result. Four initial list calls failed, then all four tools succeeded. Times below are UTC call timestamps, not completion timestamps.

| UTC | Tool | Recorded status |
| --- | --- | --- |
| 2026-11-27T17:30:03.669Z | list_claim_types | failed |
| 2026-11-27T17:30:10.897Z | list_claim_types | failed |
| 2026-11-27T17:49:54.647Z | list_claim_types | failed |
| 2026-11-27T17:51:29.367Z | list_claim_types | failed |
| 2026-11-27T17:54:28.102Z | list_claim_types | completed |
| 2026-11-27T17:54:38.980Z | verify_claim | completed |
| 2026-11-27T17:54:50.824Z | explain_verdict | completed |
| 2026-11-27T17:54:50.839Z | replay_bundle | completed |

The [repository Kiro usage record](../KIRO_USAGE.md) documents the reconnect sequence and semantic outputs: four claim types; `CONTRADICTED` verification; integrity `VERIFIED`; replay `REPRODUCED` with equal verdict hashes and contract 1.2.0. The Windows MCP verification was `UNENFORCED`; Docker isolation evidence is separate. The extracted wrapper CSV corroborates execution status, not response contents or the exact cause of reconnection.

The scanned corpus reports 47 MCP calls and 36 explicit successes. The final eight are not added to those totals because overlap is possible. [Sanitized correlation records](verification/mcp-executions.csv) omit raw identifiers and arguments.

The owner reported original transcript SHA-256 `293458D0E3CE1519D2B1F3CA410C1A2AE71F548782DAE488C24F6E7AF192B642`. Raw transcript not included or independently rehashed here.
