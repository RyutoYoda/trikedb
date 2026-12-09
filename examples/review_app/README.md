# TrikeDB ontology editor example

This fictional browser app edits a TrikeDB graph and its linked Markdown files.
It keeps edits as a local draft, shows a diff, and can optionally open a draft
pull request through a GitHub App. It contains no company graph or credentials.

![TrikeDB ontology editor with a fictional branching workflow](../../docs/edit_ontology.png)

## Run the local example

From the repository root:

```sh
docker compose -f examples/review_app/compose.yaml up --build -d
```

Open <http://127.0.0.1:8765/>. The local editor reads the multi-team
`examples/workspace_split/workspace.yaml` manifest. Choose a workspace in the
left sidebar to edit that team's YAML. Without GitHub configuration, changes
remain in the browser; **Review changes** shows the proposed YAML and Markdown
diff but cannot publish a pull request.

Stop the app when finished:

```sh
docker compose -f examples/review_app/compose.yaml down
```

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

The local Northstar Air sample includes multiple teams, workflows, Playbooks,
Skills, MCP server nodes, and shared agent resources. The Cloudflare read-only
preview continues to use the compact `demo.yaml` sample.

## Optional GitHub App publishing

For the setup wizard, deploy behind HTTPS and configure `PUBLIC_BASE_URL` and a
random `SETUP_TOKEN` of at least 24 characters. Open **Connect GitHub**, enter
the setup token and repository/YAML path. To show the workspace selector,
configure the path to `examples/workspace_split/workspace.yaml`; selecting a
workspace then edits only its mapped YAML file. Register the preconfigured GitHub
App, install it only on that repository, then check the connection. The
[manifest flow](https://docs.github.com/en/apps/sharing-github-apps/registering-a-github-app-from-a-manifest)
requests repository `Contents: Read and write` and `Pull requests: Read and
write`; webhooks are disabled. The setup token is not a PAT or GitHub
installation token. The server stores the generated private key with mode 0600
in the named `/state` volume and obtains short-lived installation tokens.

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

This sample uses one shared editor token and browser-local drafts. For a
multiuser deployment, add authenticated access control and TLS in front of the
service, scope each user's authorization, and record the authenticated identity
in the PR. Do not expose the sample as an anonymous editor.

## Cloudflare Workers preview

The Worker serves the same fictional editor as a public, stateless demo. It
bundles the graph, linked Markdown, and editor assets; it validates changes and
shows YAML/Markdown diffs. It has no GitHub App flow, persistent server drafts,
or PR publishing. Do not include private names, data, or secrets in a graph
deployed as Worker assets.

```sh
cd examples/review_app/cloudflare
npm ci
npx wrangler login   # once per Cloudflare account
npm run dev          # local Worker at http://localhost:8787
npm run deploy       # deploy to your workers.dev subdomain
```

Choose an available Worker name in `wrangler.jsonc` before deploying. The
build copies `index.html`, `app.css`, `app.js`, `editor_domain.js`, the logo,
the fictional graph, and its linked Markdown into `dist/`. `dist/`,
`node_modules/`, Wrangler state, and local environment files are ignored by
Git.
