"""In-cluster smoke and parity client against a running ragapi.

    RAG_SMOKE_BASE_URL=http://rag-api:8000 python -m ragapi.smoke

Checks: /healthz and /readyz answer 200; one /chat returns an answer and an
X-Trace-Id header; one /chat/stream returns text; when RAG_API_KEY is set, a
wrong key gets 401; and the golden set (RAG_SMOKE_GOLDEN, default
eval/golden.jsonl) runs through /search and is scored by the eval harness's own
code. The key is read from RAG_API_KEY and never printed.

Output contract (scripts/e2e/50-smoke.sh and 60-otel-check.sh read it): one line
per check, a SMOKE PASS or SMOKE FAIL line, and then, always as the LAST line,
one JSON object:
    {"trace_id": "<the /chat trace id>", "requests": <requests sent>, "metrics": {...}}
where "metrics" has the same shape as eval-results.json's "metrics", for the
parity comparison. Exit code 0 when every check passes, 1 otherwise.
"""

import json
import os
import re
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

from .eval.harness import K, evaluate, load_golden

TIMEOUT_S = 10
TRACE_ID = re.compile(r"^[0-9a-f]{32}$")
DEFAULT_GOLDEN = Path("eval/golden.jsonl")

# (method, path, headers, JSON body or None) -> (status, headers, body text)
Request = Callable[[str, str, dict[str, str], dict | None], tuple[int, dict[str, str], str]]


def http_request(base_url: str) -> Request:
    def send(method: str, path: str, headers: dict[str, str], body: dict | None) -> tuple[int, dict[str, str], str]:
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(base_url.rstrip("/") + path, data=data, method=method)  # noqa: S310
        req.add_header("Content-Type", "application/json")
        for name, value in headers.items():
            req.add_header(name, value)
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:  # noqa: S310
                return resp.status, dict(resp.headers.items()), resp.read().decode("utf-8")
        except urllib.error.HTTPError as err:
            return err.code, dict(err.headers.items()), err.read().decode("utf-8", "replace")

    return send


class _Counted:
    """Counts every request sent, so the telemetry check can compare the
    collector's request counter with it."""

    def __init__(self, send: Request):
        self.send = send
        self.count = 0

    def __call__(self, method, path, headers, body):
        self.count += 1
        return self.send(method, path, headers, body)


def run_checks(send: Request, api_key: str | None, golden: list[dict]) -> dict:
    """Returns the check rows (name, passed, short detail), the /chat trace id,
    the parity metrics and the number of requests sent. A detail never holds a
    header value other than the trace id, and never the key."""
    send = _Counted(send)
    auth = {"X-API-Key": api_key} if api_key else {}
    chat_body = {"session_id": "smoke", "message": "what is on invoice INV-70481?"}
    out = {"checks": [], "trace_id": "", "metrics": {}}

    def check(name: str, fn: Callable[[], tuple[bool, str]]) -> None:
        try:
            ok, detail = fn()
        except (OSError, ValueError, KeyError) as err:  # refused, timeout, bad JSON, bad shape
            ok, detail = False, type(err).__name__
        out["checks"].append((name, ok, detail))

    def status_is(path: str, expected: int) -> Callable[[], tuple[bool, str]]:
        def fn():
            status, _, _ = send("GET", path, {}, None)
            return status == expected, f"status {status}"

        return fn

    def chat():
        status, headers, text = send("POST", "/chat", auth, chat_body)
        trace_id = {k.lower(): v for k, v in headers.items()}.get("x-trace-id", "")
        answer = json.loads(text).get("answer", "") if status == 200 else ""
        ok = status == 200 and bool(answer) and bool(TRACE_ID.match(trace_id))
        if ok:
            out["trace_id"] = trace_id
        return ok, f"status {status}, trace id {trace_id or 'missing'}"

    def stream():
        status, _, text = send("POST", "/chat/stream", auth, chat_body)
        return status == 200 and bool(text.strip()), f"status {status}, {len(text)} chars"

    def wrong_key():
        status, _, _ = send("POST", "/search", {"X-API-Key": "smoke-wrong-key"}, {"query": "x"})
        return status == 401, f"status {status}"

    def search(query: str, k: int) -> list[str]:
        status, _, text = send("POST", "/search", auth, {"query": query, "k": k})
        if status != 200:
            raise ValueError(f"/search status {status}")
        return [hit["id"] for hit in json.loads(text)["results"]]

    def parity():
        out["metrics"] = evaluate(search, golden, K)["metrics"]
        return True, f"{len(golden)} queries, overall {json.dumps(out['metrics']['overall'], sort_keys=True)}"

    check("healthz", status_is("/healthz", 200))
    check("readyz", status_is("/readyz", 200))
    check("chat", chat)
    check("chat_stream", stream)
    if api_key:
        check("wrong_key_401", wrong_key)
    check("golden_search", parity)
    out["requests"] = send.count
    return out


def main(send: Request | None = None) -> int:
    base_url = os.environ.get("RAG_SMOKE_BASE_URL", "").strip()
    if not base_url and send is None:
        print("SMOKE FAIL: RAG_SMOKE_BASE_URL is not set")
        return 1
    api_key = os.environ.get("RAG_API_KEY") or None
    golden = load_golden(Path(os.environ.get("RAG_SMOKE_GOLDEN") or DEFAULT_GOLDEN))
    result = run_checks(send or http_request(base_url), api_key, golden)
    for name, ok, detail in result["checks"]:
        print(f"{'ok  ' if ok else 'FAIL'} {name}: {detail}")
    failed = [name for name, ok, _ in result["checks"] if not ok]
    print(f"SMOKE FAIL: {', '.join(failed)}" if failed else f"SMOKE PASS: {len(result['checks'])} checks")
    print(
        json.dumps(
            {"trace_id": result["trace_id"], "requests": result["requests"], "metrics": result["metrics"]},
            sort_keys=True,
        ),
        flush=True,
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
