# 0004. Python 3.14 slim base, pinned by digest

`python:3.14-slim-trixie`, pinned by its multi-arch index digest (`docs/pins.md`). In December 2026, 3.13 is security-only and 3.15 is a few weeks old. Every runtime dependency was checked to have both manylinux x86_64 and aarch64 wheels for 3.14 before this was fixed.

**Cost:** a base-image CVE turns the scan red with no code change; the fix is a digest bump.
