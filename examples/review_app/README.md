# TrikeDB ontology editor example

This fictional browser app edits a TrikeDB graph and its linked Markdown files.
The sample includes a workspace selector over Northstar Air's team graphs.
Open the [Cloudflare Worker editor](https://trikedb-ontology-editor-demo.r-libra6788.workers.dev/)
to edit the fictional sample and preview YAML diffs. The demo is protected by
Cloudflare Access and its GitHub App flow can create draft PRs. The separate
container example also supports GitHub App publishing on ECS or another platform.
This sample contains no company data or credentials.

![TrikeDB ontology editor with a fictional branching workflow](../../docs/edit_ontology.png)

The container reads the multi-team `examples/workspace_split/workspace.yaml`
manifest. Choose a workspace in the left sidebar to edit that team's YAML.
The image supports GitHub App draft PR publishing and can run as an ECS service
with the app credentials configured as secrets and persistent `/state` storage.
The Compose file is used by CI; it is not required for a deployment.

## How the editor maps to YAML

- **Workflows** edit the `ontology.workflows:` section. Steps are connected in the
  canvas; `next` defines sequence and branches. Workflow and step IDs refer to
  definitions in `ontology.nodes:`.
- **Nodes and relations** edit reusable graph nodes and `ontology.triples:`. New nodes
  get a hidden `urn:uuid:...` ID. Existing IDs remain stable. The `label` is
  the display name; `type` identifies the node category when the YAML is read
  again.
- **Playbooks / Skills** manage Markdown resources. A Playbook is a
  `type: playbook` node with a relative `.md` path and priority from 0 to 100.
  `scope: global` applies before workflow selection; otherwise, link it to a
  workflow with `READ_PLAYBOOK` (`HAS_PLAYBOOK` is retained as a legacy alias).
  A Skill is a `type: skill` node with a
  `SKILL.md` path, linked from a step with `USES`.
- **MCP plugins** manage `type: mcp_server` nodes. Link a server from a step
  with `USES`. The graph stores the node's identity and purpose; the trusted
  host supplies its live tool catalog, input schemas, connection, and
  credentials. The agent chooses a tool at runtime. The editor does not store
  endpoints or credentials. Copy the MCP node ID from its details when setting
  up the host-side mapping.
- **Workspace selector** appears when the configured YAML is a `graphs:`
  manifest. It switches the editor to one listed graph file, so draft changes
  target that team's YAML without merging separate graphs.

The TrikeDB graph viewer explores the graph and filters node types and
relationships. The editor changes the same YAML and its linked Markdown files.
Use the viewer for graph-wide exploration and the editor for reviewed changes.

The Northstar Air sample includes multiple teams, workflows, Playbooks,
Skills, MCP server nodes, and shared agent resources. The Cloudflare Worker
bundles those team graphs for its initial preview and can switch to a selected
GitHub repository after the GitHub App is connected. The App private key is
encrypted with a Worker secret before it is stored in D1; it is never sent to
the browser or included in graph assets.

## Optional GitHub App publishing

For the Cloudflare Worker, open **Connect GitHub** while signed in through the
configured Cloudflare Access policy, then enter the repository and the graph
manifest path such as `examples/workspace_split/workspace.yaml`. A `graphs:`
manifest keeps the workspace selector active and targets each team's YAML.
Register the private GitHub App, install it only on that repository, and check
the connection. Access exposes only the exact `/api/setup/callback` path so GitHub
can finish registration; the rest of the editor remains private. The
[manifest flow](https://docs.github.com/en/apps/sharing-github-apps/registering-a-github-app-from-a-manifest)
requests repository `Contents: Read and write` and `Pull requests: Read and
write`; webhooks are disabled. The Worker encrypts the generated private key
using the `APP_ENCRYPTION_KEY` secret and stores the ciphertext and setup
metadata in D1.
It obtains short-lived installation tokens for GitHub API calls. The container
deployment instead stores its key in the mounted `/state` volume.

To use an App you registered yourself, set `GITHUB_REPOSITORY`,
`GITHUB_GRAPH_PATH`, `GITHUB_APP_ID`, `GITHUB_INSTALLATION_ID`,
`GITHUB_APP_PRIVATE_KEY_FILE`, and `EDITOR_TOKEN`. Mount the key read-only;
never put it in an image, source file, or build argument.

The editor fetches the current `main` YAML and linked Markdown, rejects stale
drafts, and previews the complete diff before it creates a draft PR. After
reload, it checks the PR status and returns to current `main` after merge or
close. **Review graph PRs** lists open PRs that change the configured graph or
its linked Markdown, regardless of whether the editor created them. A valid
GitHub suggestion on that graph YAML can be previewed and applied to the same
repository branch after the head and diff are rechecked. Suggestions from
forks remain read-only. The editor does not submit reviews, assign reviewers,
or merge pull requests.

This sample uses browser-local drafts. The Worker deployment is restricted to
the configured Cloudflare Access identity; do not expose it as an anonymous
editor. For a multiuser deployment, scope each user's authorization and record
the authenticated identity in the PR.

## Cloudflare Workers deployment

The Worker serves the workspace-aware editor and can create GitHub draft PRs
after the GitHub App is connected. It bundles the fictional team graphs and
linked Markdown for its initial preview, then reads the configured repository
and writes reviewed changes to a draft branch. Keep Cloudflare Access enabled
and do not include private names, data, or secrets in graph assets.

```sh
cd examples/review_app/cloudflare
npm ci
npx wrangler login   # once per Cloudflare account
npx wrangler d1 migrations apply trikedb-ontology-editor-state --remote
openssl rand -base64 32 | npx wrangler secret put APP_ENCRYPTION_KEY
npm run deploy       # deploy to your workers.dev subdomain
```

Protect the Worker with a Cloudflare Access allow policy for the intended user.
Add one public path override for `/api/setup/callback`; GitHub must reach that
one-time state-checked endpoint, while the editor and all other API routes stay
behind Access. The configured D1 database ID in `wrangler.jsonc` must belong to
the deploying Cloudflare account.

Choose an available Worker name in `wrangler.jsonc` before deploying. The
build bundles the workspace manifest's YAML files, Markdown resources, editor
assets, and logo into `dist/`. `dist/`,
`node_modules/`, Wrangler state, and local environment files are ignored by
Git.
