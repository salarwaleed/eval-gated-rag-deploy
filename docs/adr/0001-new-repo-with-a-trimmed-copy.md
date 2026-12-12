# 0001. New repo with a trimmed copy of the invoice service

**Context.** The delivery work (container, Kubernetes, Terraform, eval gate) needs a service whose retrieval quality can really drop, so the gate means something.

**Options.** (a) Add the infrastructure to the invoice repo. (b) A fresh hello-world service. (c) A new repo with a trimmed copy of the invoice service's retrieval core.

**Decision.** (c). The invoice repo is about RAG, MCP and Slack; about 70 infrastructure files would bury that. Its service also needed a live key at import time, and its dependency set installs to about 770 MB, which would make a large image with a long CVE list. A hello-world API would make the gate meaningless.

**Cost.** Two repos share about 150 lines of retrieval code. The README names the source repo and commit and says what changed.
