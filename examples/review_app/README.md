# TrikeDB ontology editor example

This fictional browser app edits a TrikeDB graph and its linked Markdown files.
The sample includes a workspace selector over the fictional Dinosaur Egg team's
graphs. Deploy the Cloudflare Worker to your own account using the steps below,
or run the separate container example on ECS or another platform. The sample
data is fictional and contains no personal information, company data, or
credentials.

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

The Dinosaur Egg sample includes multiple teams, workflows, Playbooks,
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

Drafts stay in the user's browser until a draft PR is created. The Worker does
not authenticate requests by itself: every deployment must put Cloudflare
Access in front of it before connecting GitHub. This sample has one shared
GitHub repository connection, so it is not a multi-tenant editor.

## Deploy the sample to Cloudflare Workers

Each person deploys a separate copy into their own Cloudflare account. The
bundled fictional graphs work without connecting GitHub. Connecting GitHub is
optional and enables draft PR publishing for the repository you choose.

You need a Cloudflare account with Workers, D1, and Cloudflare Zero Trust Access
available, plus Node.js and npm. Do not add real customer, employee, or company
data to the bundled YAML or Markdown files.

### 1. Create a D1 database

```sh
cd examples/review_app/cloudflare
npm ci
npx wrangler login
npx wrangler d1 create trikedb-ontology-editor-state
```

The command prints a database ID. In `wrangler.jsonc`, replace
`REPLACE_WITH_YOUR_D1_DATABASE_ID` with that ID. You can also change `name` to
an available Worker name; it is unique within your Cloudflare account.

### 2. Apply the D1 schema and deploy

```sh
npx wrangler d1 migrations apply trikedb-ontology-editor-state --remote
npm run deploy
```

The deployment creates a `workers.dev` URL. Before connecting GitHub or adding
the encryption secret, protect the Worker with Cloudflare Access:

1. In Cloudflare, open **Workers & Pages**, select your Worker, and open its
   **Access** settings. Require sign-in and allow only the people who should use
   this copy.
2. Add a public path override for exactly `/api/setup/callback`. GitHub needs
   to reach this callback during App registration. The Worker checks its
   single-use, expiring state value. Keep every other path behind Access.
3. Open the Worker in a private browser window. `/api/state` should show the
   Access login or denial page, not graph JSON. The editor and its API routes
   must not be anonymously reachable.

Cloudflare's [Workers Access guide](https://developers.cloudflare.com/workers/configuration/cloudflare-access/)
describes the Worker-level setting and the [public path override](https://developers.cloudflare.com/cloudflare-one/access-controls/policies/common-policies/#bypass-a-public-endpoint).

### 3. Enable optional GitHub publishing

Only after Access is working, create a random 32-byte encryption key and save it
as a Worker secret:

```sh
openssl rand -base64 32 | npx wrangler secret put APP_ENCRYPTION_KEY
```

Reload the editor and choose **Connect GitHub**. Enter the repository and graph
manifest path you intend to edit, register the private GitHub App, and install
it only on that repository. The Worker stores its private key encrypted in D1;
the browser never receives it. The App requests repository contents and pull
request write access so it can create draft PRs. Never add the private key or
encryption key to YAML, source files, or Git.

This example is a single shared editor instance, not a multi-tenant service. If
multiple people can pass the Access policy, they share the configured GitHub
repository connection and its ability to create draft PRs. Use a narrowly
scoped Access allow policy, and do not expose the Worker anonymously.

The build bundles the workspace manifest's YAML files, Markdown resources,
editor assets, and logo into `dist/`. `dist/`, `node_modules/`, Wrangler state,
and local environment files are ignored by Git.

### Generate a YAML draft from a document

The editor can extract text from `.md`, `.txt`, `.csv`, `.docx`, and `.xlsx`
files and ask Cloudflare Workers AI for an additive ontology YAML draft. For
Google Docs, download the document as `.docx` first. The app sends extracted
text to the selected Workers AI model; it does not upload or retain the original
file. The draft stays in the browser until the user reviews it and explicitly
opens the normal YAML diff / draft PR flow. The model cannot update the graph on
its own.

The complete `examples/trikedb_ontology_template.yaml` is supplied internally
as a format reference. Its fictional facts are explicitly excluded as evidence.
The first-party default is Cloudflare-hosted
`@cf/ibm-granite/granite-4.0-h-micro`; `@cf/openai/gpt-oss-20b` is also
available from the model selector. No model API key is needed. Workers AI's
free allocation is 10,000 Neurons per account per day; overage requires a Paid
Workers plan and is billed, so monitor usage and keep the Worker behind Access.

To enable this feature in your own deployment, the Wrangler config must include
the `AI` binding (the example config already does):

```jsonc
"ai": { "binding": "AI" }
```

The browser limits each generation to 10 files, 5 MB per file, and 20,000
extracted characters total. The Worker splits extracted text into overlapping
4,000-character chunks, sends every chunk with the complete generic YAML
template and format-only few-shot examples, then merges duplicate facts and
stops on conflicting definitions or any invalid chunk. One file may therefore
make several sequential model requests. Generated drafts are capped at 80
nodes, 160 relationships, and 120 KB. Only additive changes pass the review
route; edits or deletions to existing definitions are rejected. See
[`trikedb_quickstart.ipynb`](../trikedb_quickstart.ipynb) for the Google Colab
example. It uses the same shared generation guidelines through Gemini's OpenAI-compatible
Chat Completions API, with a Gemini API key stored in Colab Secrets. The editor
continues to use Cloudflare Workers AI and requires no model API key. The two
entry points therefore share extraction rules, while their models and providers
can differ.
