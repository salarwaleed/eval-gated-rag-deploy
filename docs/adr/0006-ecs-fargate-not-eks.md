# 0006. ECS Fargate, not EKS

Fargate is the usual home for one small API and has no control-plane fee; EKS costs about $73 a month before any node. Kubernetes skill is shown for real on kind. An unapplied EKS stack would be several hundred lines nobody can verify.

**Cost:** the repo holds two descriptions of the same deployment (Kubernetes manifests and an ECS task definition). LEARN.md turns that into a mapping table.
