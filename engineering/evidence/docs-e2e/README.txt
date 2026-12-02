docs-e2e, 2026-12-01/02. Two agents tested the Docs against the live service (a walkthrough from the
site URL alone) and against the code (a read-only audit at origin/main 6d9f1200). Their findings,
fixed in the docs on the owner's ruling ("fix the docs now and track the D-19 parts"):

red.txt     site/tests/test_docs_match_service.py before the fixes: 10 failed, each on a finding
green.txt   the same file plus test_docs_mcp_operations.py after: 17 passed
lint.txt    make lint: 0
types.txt   make types: 0
verify.txt  make verify: 8390 passed, 1 failed (test_graph_copy_is_identical: AGENTS.md changed, so the
            graph copy must follow); with the new copy staged in a graph worktree at origin/main, the
            walkthrough file passes, 6 passed
shots/      fixture site at 1440 and 390 px; overflow.json: no page scrolls sideways (all 0)

Aristotle: aristotlelib 3.5.0's PyPI description, read 2026-12-02: "It doesn't verify pure
mathematics or Lean you write: a project with only Lean files runs and verifies nothing."
Tracked, not built: F05-T34 (recovery code), T35 (GitHub rate tier), T36 (second proof); F05-Q33.
