from pathlib import Path
import hashlib, csv
from decimal import Decimal
root = Path(__file__).resolve().parents[1]
for line in (root / "EVIDENCE_MANIFEST.sha256").read_text().splitlines():
    digest, name = line.split("  ", 1)
    assert hashlib.sha256((root / name).read_bytes()).hexdigest() == digest, name
with (root / "verification/credit-sets.csv").open() as f:
    rows = list(csv.DictReader(f))
assert len(rows) == 43
assert sum(Decimal(r["credits"]) for r in rows) == Decimal("3210.48156672842453354")
assert sum(int(r["unique_request_count"]) for r in rows) == 2745
with (root / "verification/historical-hash-checks.csv").open() as f:
    rows = list(csv.DictReader(f))
assert len(rows) == 54 and all(r["expected_sha256"] == r["actual_sha256"] and r["status"] == "PASS" for r in rows)
with (root / "verification/mcp-executions.csv").open() as f:
    rows = list(csv.DictReader(f))
assert len(rows) == 8 and all(r["result_found"] == "True" and r["result_count"] == "1" for r in rows)
assert sum(r["success"] == "True" for r in rows) == 4
assert {r["tool"] for r in rows if r["success"] == "True"} == {"list_claim_types", "verify_claim", "explain_verdict", "replay_bundle"}
print("PASS: package hashes and published summary arithmetic; not source authentication")
