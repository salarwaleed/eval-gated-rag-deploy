"""SHA-pin test: every action and image reference matches docs/pins.md.

Checks, over .github/workflows/, examples/workflows/, every Dockerfile, deploy/
and scripts/e2e/:
  - every `uses:` is a local path, or owner/repo[/path]@<40-hex SHA> whose
    (repo, SHA) pair is in pins.md, with a `# <tag>` comment equal to the
    pinned tag; `docker://` references must carry a pinned index digest;
  - aquasecurity/trivy-action and aquasecurity/setup-trivy never appear;
  - every `@sha256:` digest is one of pins.md's image digests (the all-zero
    placeholder in deploy/k8s/overlays/prod-example is the one exception);
  - every external FROM in a Dockerfile is pinned by digest.

Run:  python scripts/check_pins.py            (exit 0 = pass)
      python scripts/check_pins.py --self-test (proves the checks can fail)
Standard library only, so CI runs it with the runner's python3.
"""

from __future__ import annotations

import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ZERO_DIGEST = "sha256:" + "0" * 64
PLACEHOLDER_ALLOWED = ("deploy/k8s/overlays/prod-example/",)
BANNED_ACTIONS = ("aquasecurity/trivy-action", "aquasecurity/setup-trivy")

ACTION_ROW = re.compile(r"^\|\s*([\w.-]+/[\w.-]+)\s*\|\s*(v[\w.-]+)\s*\|[^|]*\|\s*`([0-9a-f]{40})`\s*\|")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
USES = re.compile(r"^\s*(?:-\s*)?uses:\s*([^\s#]+)\s*(?:#\s*(\S+))?")
FROM = re.compile(r"^\s*FROM\s+(?:--\S+\s+)*(\S+)", re.IGNORECASE)
ARG_DEFAULT = re.compile(r"^\s*ARG\s+(\w+)=(\S+)", re.IGNORECASE)


def load_pins(pins_md: Path) -> tuple[dict[tuple[str, str], str], set[str]]:
    """Return {(repo, sha): tag} for actions and the set of image digests."""
    actions: dict[tuple[str, str], str] = {}
    digests: set[str] = set()
    in_images = False
    for line in pins_md.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            in_images = line.lower().startswith("## container images")
        m = ACTION_ROW.match(line)
        if m:
            actions[(m.group(1), m.group(3))] = m.group(2)
        elif in_images and line.startswith("|"):
            digests.update(DIGEST.findall(line))
    return actions, digests


def scanned_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for folder in (".github/workflows", "examples/workflows"):
        base = root / folder
        if base.is_dir():
            files += sorted(p for p in base.rglob("*") if p.suffix in (".yml", ".yaml"))
    files += sorted(p for p in root.rglob("Dockerfile") if ".git" not in p.parts)
    for folder in ("deploy", "scripts/e2e"):
        base = root / folder
        if base.is_dir():
            files += sorted(p for p in base.rglob("*") if p.is_file())
    return files


def check_uses(ref: str, comment: str | None, actions: dict[tuple[str, str], str], digests: set[str]) -> str | None:
    if ref.startswith("./"):
        return None
    if ref.startswith("docker://"):
        found = DIGEST.findall(ref)
        if not found or found[0] not in digests:
            return f"docker reference not pinned to a digest in pins.md: {ref}"
        return None
    if "@" not in ref:
        return f"action without a ref: {ref}"
    path, sha = ref.rsplit("@", 1)
    repo = "/".join(path.split("/")[:2])
    if repo in BANNED_ACTIONS:
        return f"banned action (ADR-10): {repo}"
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        return f"not a 40-character commit SHA: {ref}"
    tag = actions.get((repo, sha))
    if tag is None:
        return f"{repo}@{sha} is not in docs/pins.md"
    if comment != tag:
        return f"{repo}@{sha}: comment says {comment!r}, pins.md says {tag}"
    return None


def check_dockerfile_from(lines: list[str]) -> list[str]:
    problems: list[str] = []
    args: dict[str, str] = {}
    stages: set[str] = set()
    for line in lines:
        m = ARG_DEFAULT.match(line)
        if m:
            args[m.group(1)] = m.group(2)
        m = FROM.match(line)
        if not m:
            continue
        image = m.group(1)
        var = re.fullmatch(r"\$\{?(\w+)\}?", image)
        if var:
            image = args.get(var.group(1), "")
        if image.lower() in stages or image == "scratch":
            pass
        elif not DIGEST.search(image):
            problems.append(f"FROM not pinned by digest: {m.group(1)}")
        alias = re.search(r"\s+AS\s+(\S+)", line, re.IGNORECASE)
        if alias:
            stages.add(alias.group(1).lower())
    return problems


def check(root: Path) -> list[str]:
    actions, digests = load_pins(root / "docs" / "pins.md")
    if not actions or not digests:
        return ["docs/pins.md has no action rows or no image digests"]
    problems: list[str] = []
    for path in scanned_files(root):
        rel = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8")
        lines = text.splitlines()
        for number, line in enumerate(lines, 1):
            for banned in BANNED_ACTIONS:
                if banned in line:
                    problems.append(f"{rel}:{number}: banned action (ADR-10): {banned}")
            m = USES.match(line)
            if m:
                problem = check_uses(m.group(1), m.group(2), actions, digests)
                if problem:
                    problems.append(f"{rel}:{number}: {problem}")
            for digest in DIGEST.findall(line):
                if digest in digests:
                    continue
                if digest == ZERO_DIGEST and rel.startswith(PLACEHOLDER_ALLOWED):
                    continue
                problems.append(f"{rel}:{number}: digest not in docs/pins.md: {digest}")
        if path.name == "Dockerfile":
            problems += [f"{rel}: {p}" for p in check_dockerfile_from(lines)]
    return sorted(set(problems))


def self_test() -> int:
    """Each bad case must be caught, and the real tree's pins.md must load."""
    pins = (ROOT / "docs" / "pins.md").read_text(encoding="utf-8")
    actions, digests = load_pins(ROOT / "docs" / "pins.md")
    (repo, sha), tag = next(iter(actions.items()))
    digest = next(iter(digests))
    good = f"steps:\n  - uses: {repo}@{sha} # {tag}\n"
    bad_cases = {
        "tag instead of SHA": f"steps:\n  - uses: {repo}@{tag}\n",
        "unknown SHA": f"steps:\n  - uses: {repo}@{'a' * 40} # {tag}\n",
        "short SHA": f"steps:\n  - uses: {repo}@{sha[:12]} # {tag}\n",
        "wrong tag comment": f"steps:\n  - uses: {repo}@{sha} # v0.0.0\n",
        "trivy-action": f"steps:\n  - uses: aquasecurity/trivy-action@{sha} # {tag}\n",
        "unpinned docker ref": "steps:\n  - uses: docker://alpine:3\n",
    }
    failures = 0
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        (base / "docs").mkdir()
        (base / "docs" / "pins.md").write_text(pins, encoding="utf-8")
        wf = base / ".github" / "workflows"
        wf.mkdir(parents=True)

        (wf / "ci.yml").write_text(good, encoding="utf-8")
        if check(base):
            print(f"SELF-TEST FAIL: good workflow rejected: {check(base)}")
            failures += 1
        for name, content in bad_cases.items():
            (wf / "ci.yml").write_text(content, encoding="utf-8")
            if not check(base):
                print(f"SELF-TEST FAIL: not caught: {name}")
                failures += 1
        (wf / "ci.yml").write_text(good, encoding="utf-8")

        for name, content in {
            "FROM by tag": "FROM python:3.14-slim\n",
            "FROM via ARG by tag": "ARG BASE=python:3.14-slim\nFROM ${BASE} AS b\n",
            "unknown digest": f"FROM python@sha256:{'1' * 64}\n",
        }.items():
            (base / "Dockerfile").write_text(content, encoding="utf-8")
            if not check(base):
                print(f"SELF-TEST FAIL: not caught: {name}")
                failures += 1
        (base / "Dockerfile").write_text(f"ARG BASE=python@{digest}\nFROM ${{BASE}} AS b\nFROM b\n", encoding="utf-8")
        if check(base):
            print(f"SELF-TEST FAIL: good Dockerfile rejected: {check(base)}")
            failures += 1
    total = len(bad_cases) + 5
    print(f"SELF-TEST {'FAIL' if failures else 'PASS'}: {total - failures} of {total} cases")
    return 1 if failures else 0


def main(argv: list[str]) -> int:
    if argv[1:] == ["--self-test"]:
        return self_test()
    problems = check(ROOT)
    for problem in problems:
        print(f"PIN FAIL: {problem}")
    if problems:
        return 1
    count = len(scanned_files(ROOT))
    print(f"PIN PASS: {count} files checked against docs/pins.md")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
