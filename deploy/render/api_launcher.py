"""Render launcher for the certified VerdictKit API (deployment/render-demo branch only).

Runs the unmodified ``verdictkit.api.__main__.main()`` with its fail-closed startup checks
(judge mode, ENFORCED isolation, signing key) and changes only how uvicorn serves it:

* host forced to 127.0.0.1: the backend is never reachable from outside the container;
* access log off: request paths (which carry case ids) never reach a log (SECURITY_REVIEW_BATCH3 NB-3);
* no ``Server`` header, no proxy-header trust, bounded concurrency.

No engine module is edited. The wrapper patches ``uvicorn.run`` before ``main()`` looks it up.
"""
from __future__ import annotations

import sys

LOOPBACK = "127.0.0.1"


def _guard_argv(argv: list[str]) -> None:
    if "--host" in argv:
        i = argv.index("--host")
        if i + 1 >= len(argv) or argv[i + 1] != LOOPBACK:
            print("VK_STARTUP_ERROR=CONFIG_INVALID:HOST_NOT_LOOPBACK", file=sys.stderr)
            raise SystemExit(2)


def main() -> int:
    _guard_argv(sys.argv[1:])
    import uvicorn

    original_run = uvicorn.run

    def loopback_run(app, **kwargs):  # type: ignore[no-untyped-def]
        kwargs["host"] = LOOPBACK
        kwargs["access_log"] = False
        kwargs["server_header"] = False
        kwargs["proxy_headers"] = False
        kwargs.setdefault("limit_concurrency", 48)
        kwargs.setdefault("timeout_keep_alive", 5)
        kwargs.setdefault("log_level", "warning")
        return original_run(app, **kwargs)

    uvicorn.run = loopback_run
    from verdictkit.api.__main__ import main as certified_main

    return certified_main()


if __name__ == "__main__":
    raise SystemExit(main())
