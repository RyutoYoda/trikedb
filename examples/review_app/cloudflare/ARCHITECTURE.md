# Cloudflare Worker editor architecture

The Worker uses three boundaries so the private demo supports GitHub saving without
mixing credentials, HTTP handling, and graph rules:

- `domain/graph.js` contains pure graph-edit and validation rules.
- `application/editorService.js` prepares previews and exposes the workspace and
  publication use cases. It depends on ports, not Cloudflare or GitHub APIs.
- `adapters/bundledWorkspaceRepository.js` serves the fictional starter graph;
  `adapters/githubApp.js` handles the GitHub App, D1 setup store, repository
  reads, and draft PR publisher. `worker.js` is the HTTP entry point and
  composition root.

GitHub credentials stay in infrastructure. The GitHub App private key is
encrypted with the `APP_ENCRYPTION_KEY` Worker secret before it is stored in D1.
The browser never receives it. The existing Cloudflare Access application
protects the editor and all setup APIs; only the one-time GitHub manifest
callback path is public. The callback validates a random, expiring state value
stored in D1. The App is private and requests only repository contents and pull
request write permissions, with installation scoped by the user to the chosen
repository.
