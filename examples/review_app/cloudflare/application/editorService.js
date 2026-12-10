import { createTwoFilesPatch } from "diff";
import { stringify } from "yaml";
import {
  applyOperations,
  validMarkdownPath,
  validText,
  toNestedYaml,
} from "../domain/graph.js";

async function digest(value) {
  const bytes = new TextEncoder().encode(value);
  const hash = await crypto.subtle.digest("SHA-256", bytes);
  return [...new Uint8Array(hash)]
    .map((byte) => byte.toString(16).padStart(2, "0"))
    .join("");
}

/** Application use case: validate edits and prepare a reviewable proposal. */
export async function previewProposal(selected, proposal) {
  if (proposal.base_sha !== selected.sha) {
    const error = new Error("Canonical YAML changed. Reload before editing.");
    error.status = 409;
    throw error;
  }
  const source = validText(proposal.source, "source", 1000);
  const reason = validText(proposal.reason, "reason", 2000);
  if (
    reason.length < 5 || !Array.isArray(proposal.operations)
    || proposal.operations.length < 1 || proposal.operations.length > 30
  ) {
    throw new Error("A source, reason, and 1-30 changes are required");
  }

  const updatedGraph = applyOperations(selected.graph, proposal.operations, source);
  const updatedYaml = stringify(toNestedYaml(updatedGraph));
  const changedFiles = {};
  for (const operation of proposal.operations) {
    if (
      operation.kind !== "node"
      || !["playbook", "skill"].includes(operation.type)
      || !Object.hasOwn(operation, "content")
    ) continue;
    const file = validMarkdownPath(operation.path, "Markdown path");
    if (
      typeof operation.content !== "string" || !operation.content.trim()
      || new TextEncoder().encode(operation.content).length > 200_000
    ) {
      throw new Error("Markdown must contain text and stay under 200 KB");
    }
    if ((selected.markdown_files || {})[file] !== operation.content) {
      changedFiles[file] = operation.content;
    }
  }

  const diffs = [];
  if (selected.yaml !== updatedYaml) {
    diffs.push(createTwoFilesPatch(
      `a/${selected.file}`, `b/${selected.file}`, selected.yaml, updatedYaml,
    ));
  }
  const separator = selected.file.lastIndexOf("/");
  const workspaceRoot = separator < 0 ? "" : selected.file.slice(0, separator);
  for (const [file, content] of Object.entries(changedFiles)) {
    const path = workspaceRoot ? `${workspaceRoot}/${file}` : file;
    diffs.push(createTwoFilesPatch(
      `a/${path}`,
      `b/${path}`,
      (selected.markdown_files || {})[file] || "",
      content,
    ));
  }
  if (!diffs.length) throw new Error("No change");

  const previewHash = await digest(
    selected.id + selected.sha + updatedYaml + JSON.stringify(changedFiles)
      + source + reason,
  );
  return {
    base_sha: selected.sha,
    preview_hash: previewHash,
    diff: diffs.join("\n"),
    updated_yaml: updatedYaml,
    changed_files: changedFiles,
    source,
    reason,
  };
}

/**
 * @typedef {Object} WorkspaceRepository
 * @property {(id: string | null) => Promise<object | null>} find
 * @property {() => Promise<string>} version
 * @typedef {Object} ProposalPublisher
 * @property {(request: object) => Promise<{number: number, url: string}>} createDraftPullRequest
 */

/** Composition-ready application boundary; adapters are supplied by the Worker. */
export function createEditorService({ workspaceRepository, proposalPublisher = null }) {
  return {
    publishingEnabled: Boolean(proposalPublisher),
    async getWorkspace(id) {
      return workspaceRepository.find(id);
    },
    async getVersion() {
      return workspaceRepository.version();
    },
    async preview(id, proposal) {
      const workspace = await workspaceRepository.find(id);
      if (!workspace) throw new Error("Unknown workspace");
      return previewProposal(workspace, proposal);
    },
    async publish(id, proposal, context) {
      if (!proposalPublisher) {
        const error = new Error(
          "GitHub publishing is not configured for this demo Worker",
        );
        error.status = 503;
        throw error;
      }
      const workspace = await workspaceRepository.find(id);
      if (!workspace) throw new Error("Unknown workspace");
      const prepared = await previewProposal(workspace, proposal);
      if (
        !proposal.preview_hash
        || proposal.preview_hash !== prepared.preview_hash
      ) {
        const error = new Error("Preview the current YAML diff before publishing");
        error.status = 409;
        throw error;
      }
      return proposalPublisher.createDraftPullRequest({
        workspace,
        proposal,
        prepared,
        context,
      });
    },
  };
}
