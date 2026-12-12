# Deliberately bad, never built. `trivy config --skip-check-update` must report
# at least one finding here (no USER: the container runs as root, DS-0002,
# HIGH). If it reports none, the embedded checks are not running and the
# config scan in CI is failing open, so the iac job stops.
FROM python:3.14-slim-trixie@sha256:38252129834048ebaf378a26f982717f92dc6328708291e8638eb3d9c5940e58
CMD ["python", "-c", "print('fixture')"]
