# 0012. No update bot, no scheduled workflow

Unattended update pull requests pile up on a portfolio repo, so pins are updated by hand. Dependabot **alerts** (no pull requests) and a ruleset on `main` requiring the checks are worth having; they are settings on the owner's account, not files in the repo.

**Cost:** a new CVE in a pinned component is seen only on the next push.
