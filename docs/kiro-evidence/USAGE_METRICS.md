# Usage audit

The supplied attribution export was inspected on December 3, 2026. All 43 accepted request sets have exactly one credit value, only the `verdictkit_metadata` scope hint, and mutually disjoint hashed request identifiers. Summing their decimal values gives **3210.48156672842453354 credits**, across 2,745 distinct identifiers. Session metadata associates 28 records with VerdictKit workspace/root paths; 25 have transcripts. Two additional metadata records were unattributed and lacked transcripts.

The owner reported an account dashboard estimate of 3,367.91 competition credits. Its screenshot was not available in the current file set, so it is not published as verified visual evidence. The difference (157.42843327157546646 credits) is not a proven allocation of other usage. Credits are not tokens, and these are not vendor-certified billing totals.

The collector traversed four discovered roots, considered 1,079 files and eight archives, and reported zero errors or limits. The 4,220 unique tool-call identifiers and 26 names are corpus-wide, not a separately proven project-only count. The 57 start and 57 completion subagent events include duplicate exports; distinct subagent executions were not recovered by this collector.

[Sanitized credit-set rows](verification/credit-sets.csv) allow recomputation of the subtotal and request counts. Original hashed request identifiers are deliberately omitted from public rows; the disjointness check was performed on the supplied private export. [Machine-readable summary](usage-summary.json) includes source file fingerprints. The public rows do not independently prove source authenticity or attribution.

## Selected tool records

| Tool | Count | Explicit success |
| --- | ---: | ---: |
| delete_file | 9 | 9 |
| execute_pwsh | 1576 | 1452 |
| file_search | 28 | 28 |
| fs_append | 9 | 9 |
| fs_write | 198 | 195 |
| grep_search | 457 | 457 |
| list_directory | 122 | 121 |
| list_processes | 1 | 0 |
| load_resource | 26 | 25 |
| read_file | 794 | 791 |
| remote_web_search | 22 | 22 |
| str_replace | 744 | 741 |
| task_get | 4 | 4 |
| task_list | 4 | 4 |
| task_status | 9 | 9 |
| task_update | 12 | 10 |
| tool::control_pwsh_process | 17 | 17 |
| tool::createHook | 3 | 3 |
| tool::list_processes | 4 | 4 |
| tool::verdictkit::explain_verdict | 6 | 6 |
| tool::verdictkit::list_claim_types | 18 | 7 |
| tool::verdictkit::replay_bundle | 5 | 5 |
| tool::verdictkit::verify_claim | 18 | 18 |
| update_session_information | 15 | 15 |
| validate_spec_format | 66 | 63 |
| web_fetch | 53 | 52 |
