# Cloudflare Worker editor architecture

The Worker uses three boundaries so the public demo can gain GitHub saving without
mixing credentials, HTTP handling, and graph rules:

- `domain/graph.js` contains pure graph-edit and validation rules.
- `application/editorService.js` prepares previews and exposes the workspace and
  publication use cases. It depends on ports, not Cloudflare or GitHub APIs.
- `adapters/bundledWorkspaceRepository.js` serves the fictional demo graph.
  `worker.js` is the HTTP entry point and composition root.

GitHub authentication and PR creation belong in infrastructure adapters. A
future GitHub adapter will implement `workspaceRepository.find()` against the
selected repository and `proposalPublisher.createDraftPullRequest()` using
short-lived GitHub App installation tokens. Its private key will live in a
Cloudflare secret or encrypted storage, never in the browser or graph bundle.
The current public Worker intentionally has no GitHub credentials and only
supports editing in the browser and reviewing a YAML diff.
