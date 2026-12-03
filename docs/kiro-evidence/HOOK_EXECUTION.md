# Automatic security hook

The existing [Kiro usage record](../KIRO_USAGE.md) reports that a Kiro agent save of a harmless Python file triggered the LLM fence command `uv run pytest tests/contract/test_llm_fence.py -q`. An independent process observer recorded IDE ancestry and a temporary pytest plugin recorded exit code 0, 61 collected, 61 passed and zero failed. A text-file save did not trigger the hook. This is repository-documented evidence; the underlying private process capture is not independently available in this package.

Four hooks are visible in the owner screenshot. Only the LLM fence automatic pass is established by the cited record; configured contract hooks and manually executed tests are not equivalent to automatically observed passes.
