# 0013. Publish amd64; one architecture-neutral Dockerfile

**Options.** (a) amd64 everywhere, emulated on an Apple Silicon machine. (b) A multi-arch publish from CI. (c) amd64 published from CI, with a native arm64 build from the same Dockerfile for local rehearsal.

- Against (a): it tests an emulator, not the image.
- Against (b), for now: a multi-arch image is a manifest list, which a `docker save` tar cannot hold, so it breaks "the scanned tar is the pushed image". It is a LEARN.md stretch exercise.

**Decision:** (c). The ECS task definition says `X86_64`, matching what CI publishes.

**Rules that keep (c) safe:**
- every `FROM`, the collector image and the kind node image are pinned by **index** digest, never a per-platform digest;
- no `--platform` in the Dockerfile;
- no dependency without both x86_64 and aarch64 wheels;
- uv is copied from its multi-arch image.

**What it means:** the arm64 rehearsal proves the Dockerfile, manifests, scripts and telemetry. It does not run the bytes CI publishes, and CI is the proof of record.
