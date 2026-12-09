---
name: release-verification
description: Verify a service release against its exact commit and deployment.
---

Check the reviewed commit, required CI results, deployment identifier, health check,
and user-visible behavior. If any evidence is missing, report the release as
unverified instead of inferring success.
