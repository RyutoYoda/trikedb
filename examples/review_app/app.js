const $ = (id) => document.getElementById(id);
let state,
  graph,
  selected,
  section = "workflows",
  draft = [],
  redoDraft = [],
  draftBaseSha = "",
  previewHash = "",
  editorToken = "";
let language =
  localStorage.getItem("trikedb-review-language") ||
  (navigator.language.startsWith("ja") ? "ja" : "en");
const messages = {
  en: {
    workspace: "Edit ontology",
    reload: "Reload",
    review: "Review changes",
    graphContent: "GRAPH CONTENT",
    explore: "Explore and edit",
    search: "Search names or IDs",
    workflows: "Workflows",
    nodesRelations: "Nodes and relations",
    draftNote:
      "Changes stay in this browser until you review them. A draft PR does not change the canonical graph.",
    add: "+ Add",
    hint: "Drag from a blue point to a white point to connect",
    reviewArrow: "Review changes →",
    edit: "EDIT",
    cancel: "Cancel",
    saveDraft: "Save to draft",
    reviewCaps: "REVIEW",
    source: "Source URL or document name",
    sourcePlaceholder: "Example: process guide, section 2",
    reason: "Reason for change (at least 5 characters)",
    reasonPlaceholder: "Why is this change needed?",
    discard: "Discard changes",
    preview: "1. Preview YAML diff",
    publish: "2. Create draft PR",
    prCreated: "Draft PR #{number} created",
    prCreatedDetail: "The proposal is ready for review. The canonical graph changes only after the PR is merged.",
    prCreatedOpen: "Open PR ↗",
    prCreatedClose: "Close",
    processMap: "Process map",
    relationMap: "Relationship map",
    linkNode: "+ Link a node",
    editWorkflow: "Edit workflow details",
    connect: "+ Connect a relationship",
    remove: "Remove",
    noSteps: "No steps yet. Use + Add to create one.",
    noRelations: "This node has no direct relationships.",
    sourceBadge: "local demo",
    githubBadge: "GitHub main",
    openPr: "PR #{number} under review ↗",
    feedback: "PR feedback",
    feedbackCaps: "PULL REQUEST",
    feedbackEmpty: "No review feedback yet.",
    feedbackError: "Could not load PR feedback.",
    suggestionCaps: "REVIEW SUGGESTION",
    suggestionTitle: "Apply suggestion",
    suggestionApply: "Commit to PR",
    suggestionDone: "The suggestion was committed to the PR branch.",
    reviewState: { APPROVED: "Approved", CHANGES_REQUESTED: "Changes requested", COMMENTED: "Review comment" },
    mergedPr: "PR #{number} was merged. Showing current main.",
    closedPr: "PR #{number} was closed. Showing current main.",
    prStatusError: "Could not check PR #{number}; current main is shown.",
    name: "Name",
    description: "Description",
    summary: "Summary",
    type: "Type",
    nextSteps: "Next step IDs (comma separated)",
    actionSettings: "Agent action (optional)",
    actionHelp: "Declare the expected effect and a trusted MCP binding. The workflow definition does not store credentials or invoke the tool by itself.",
    effectsJson: "Affected concepts (JSON list)",
    executorServer: "MCP server alias",
    executorTool: "MCP tool",
    parameterMapJson: "Tool parameter to input name (JSON mapping)",
    invalidActionJson: "Use valid JSON for affected concepts and parameter mapping.",
    insertAfter: "Insert after",
    fromNode: "From node",
    toNode: "To node",
    relationship: "Relationship",
    id: "ID",
    loaded: "Canonical YAML loaded.",
    saved:
      "Change saved in this browser. Review the YAML diff before creating a PR.",
    noChanges: "No changes to review.",
    changeCount: "change(s) to",
    addVerb: "Add",
    editVerb: "Edit",
    invalidDraft:
      "Canonical YAML changed. This draft is preserved here but cannot be published. Copy any needed edits, then discard it and edit the current graph.",
    setup: "Connect GitHub",
    setupCaps: "SETUP",
    setupHelp:
      "Register a GitHub App with the minimum repository permissions, install it on one repository, then check the connection.",
    setupToken: "Setup token",
    repo: "Repository (owner/name)",
    graphPath: "Graph YAML path on main",
    ownerType: "App owner",
    org: "Organization",
    personal: "Personal account",
    install: "Install App on the selected repository ↗",
    register: "1. Register App on GitHub",
    checkConnection: "2. Check connection",
    githubGuide: "How to register a GitHub App ↗",
    newWorkflow: "+ New workflow",
    deleteItem: "Delete",
    undo: "Undo last change",
    redo: "Redo change",
    history: "History",
    historyCaps: "CHANGES",
    historyUnavailable: "Connect GitHub to see the canonical file history.",
    historyEmpty: "No changes found for this file.",
    relatedNodes: "Related ontology nodes",
    relatedHelp: "Link reusable nodes to this step. Relationships are part of the same YAML proposal.",
    viewNode: "Open node",
    linkFromStep: "+ Link a node",
    noLinkedNodes: "No related nodes yet.",
    workerDemoPreview: "Worker demo: this YAML diff is a preview. Use the Docker example for GitHub PR publishing.",
  },
  ja: {
    workspace: "オントロジーを編集",
    reload: "再読込",
    review: "変更を確認",
    graphContent: "グラフの内容",
    explore: "追加・編集",
    search: "名前・IDで検索",
    workflows: "ワークフロー",
    nodesRelations: "ノード・関係",
    draftNote:
      "変更は確認するまでこのブラウザに保存されます。ドラフトPRでは正本は変わりません。",
    add: "＋追加",
    hint: "青い点から白い点へドラッグして接続",
    reviewArrow: "変更を確認 →",
    edit: "編集",
    cancel: "キャンセル",
    saveDraft: "下書きに保存",
    reviewCaps: "レビュー",
    source: "出典URL・資料名",
    sourcePlaceholder: "例：業務手順書の第2章",
    reason: "変更理由（5文字以上）",
    reasonPlaceholder: "なぜ変更が必要か",
    discard: "変更を破棄",
    preview: "① YAML差分を確認",
    publish: "② ドラフトPRを作成",
    prCreated: "ドラフトPR #{number}を作成しました！",
    prCreatedDetail: "レビュー用の提案を作成しました。正本グラフへの反映にはPRのマージが必要です。",
    prCreatedOpen: "PRを開く ↗",
    prCreatedClose: "閉じる",
    processMap: "工程の流れ",
    relationMap: "関係のマップ",
    linkNode: "＋ノードを紐付け",
    editWorkflow: "ワークフローの概要を編集",
    connect: "＋関係を追加",
    remove: "解除",
    noSteps: "工程がありません。＋追加で作成できます。",
    noRelations: "このノードには直接の関係がありません。",
    sourceBadge: "ローカルの例",
    githubBadge: "GitHub正本",
    openPr: "レビュー中のPR #{number} ↗",
    feedback: "PRの指摘",
    feedbackCaps: "プルリクエスト",
    feedbackEmpty: "レビュー指摘はまだありません。",
    feedbackError: "PRの指摘を取得できませんでした。",
    suggestionCaps: "変更提案",
    suggestionTitle: "提案を採用",
    suggestionApply: "PRにコミット",
    suggestionDone: "変更提案をPRブランチにコミットしました。",
    reviewState: { APPROVED: "承認", CHANGES_REQUESTED: "修正依頼", COMMENTED: "レビューコメント" },
    mergedPr: "PR #{number}はマージ済みです。最新の正本を表示しています。",
    closedPr: "PR #{number}はクローズ済みです。最新の正本を表示しています。",
    prStatusError: "PR #{number}の状態を確認できません。正本を表示しています。",
    name: "名前",
    description: "説明",
    summary: "概要",
    type: "種類",
    nextSteps: "次の工程ID（カンマ区切り）",
    actionSettings: "エージェントの操作（任意）",
    actionHelp: "変更対象と信頼済みMCPの呼び出し先を定義します。認証情報は保存されず、定義だけではツールは実行されません。",
    effectsJson: "変更対象（JSONの配列）",
    executorServer: "MCPサーバーの別名",
    executorTool: "MCPツール",
    parameterMapJson: "ツール引数と入力名（JSON）",
    invalidActionJson: "変更対象と引数対応には正しいJSONを入力してください。",
    insertAfter: "この工程の後に追加",
    fromNode: "接続元",
    toNode: "接続先",
    relationship: "関係の種類",
    id: "ID",
    loaded: "正本YAMLを読み込みました。",
    saved:
      "変更をこのブラウザに保存しました。PRの前にYAML差分を確認してください。",
    noChanges: "確認する変更はありません。",
    changeCount: "件の変更：",
    addVerb: "追加",
    editVerb: "編集",
    invalidDraft:
      "正本YAMLが更新されました。古い下書きは保存されていますが、送信できません。必要な内容を控えて破棄し、最新の正本で編集してください。",
    setup: "GitHubを接続",
    setupCaps: "初期設定",
    setupHelp:
      "必要最小限の権限でGitHub Appを登録し、対象リポジトリへインストールして接続を確認します。",
    setupToken: "セットアップ用トークン",
    repo: "リポジトリ（所有者/名前）",
    graphPath: "main上のグラフYAMLのパス",
    ownerType: "Appの所有者",
    org: "組織",
    personal: "個人アカウント",
    install: "対象リポジトリにAppをインストール ↗",
    register: "① GitHubでAppを登録",
    checkConnection: "② 接続を確認",
    githubGuide: "GitHub App の作り方 ↗",
    newWorkflow: "＋ワークフローを作成",
    deleteItem: "削除",
    undo: "直前の変更を戻す",
    redo: "変更をやり直す",
    history: "変更履歴",
    historyCaps: "変更履歴",
    historyUnavailable: "GitHubを接続すると正本ファイルの変更履歴を表示できます。",
    historyEmpty: "このファイルの変更履歴はありません。",
    relatedNodes: "この工程に関係するノード",
    relatedHelp: "再利用できるノードを工程に紐付けます。変更は同じYAMLの提案に含まれます。",
    viewNode: "ノードを開く",
    linkFromStep: "＋ノードを紐付け",
    noLinkedNodes: "関連ノードはまだありません。",
    workerDemoPreview: "WorkersのデモではYAML差分を確認できます。GitHubへのPR作成はDocker版で利用できます。",
  },
};
function t(key) {
  return messages[language][key] || key;
}
function translatePage() {
  document.documentElement.lang = language;
  document.title = `TrikeDB · ${t("workspace")}`;
  for (const element of document.querySelectorAll("[data-i18n]"))
    element.textContent = t(element.dataset.i18n);
  for (const element of document.querySelectorAll("[data-i18n-placeholder]"))
    element.placeholder = t(element.dataset.i18nPlaceholder);
  $("language").textContent = language === "ja" ? "English" : "日本語";
  $("undo").setAttribute("aria-label", t("undo"));
  $("redo").setAttribute("aria-label", t("redo"));
  $("undo").title = `${t("undo")} (⌘Z / Ctrl+Z)`;
  $("redo").title = `${t("redo")} (⇧⌘Z / Ctrl+Y)`;
  if (!$("active-pr").hidden) {
    const number = new URLSearchParams(location.search).get("pr");
    if (number)
      $("active-pr").textContent = t("openPr").replace("{number}", number);
  }
  if (!$("pr-success").hidden)
    renderPrSuccess($("pr-success").dataset.number, $("pr-link").href);
  if (state) render();
}

function renderPrSuccess(number, url) {
  $("pr-success").dataset.number = String(number);
  $("pr-success-title").textContent = t("prCreated").replace("{number}", number);
  $("pr-success-detail").textContent = t("prCreatedDetail");
  $("pr-link").href = url;
  $("pr-link").textContent = t("prCreatedOpen");
  $("pr-success-close").textContent = t("prCreatedClose");
  $("pr-success").hidden = false;
}

function status(message) {
  $("status").textContent = message;
}
function clearPrQuery() {
  const url = new URL(location.href);
  url.searchParams.delete("pr");
  history.replaceState(null, "", url.pathname + url.search + url.hash);
}
let pendingSuggestion = null;
async function openFeedback() {
  const number = Number(new URLSearchParams(location.search).get("pr"));
  if (!number) return;
  $("feedback-list").replaceChildren();
  $("feedback-status").textContent = "…";
  $("feedback-dialog").showModal();
  try {
    const response = await fetch(`/api/pr-feedback?number=${number}`, {
      cache: "no-store", headers: editorToken ? { "X-Editor-Token": editorToken } : {},
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || t("feedbackError"));
    $("feedback-status").textContent = result.feedback.length ? "" : t("feedbackEmpty");
    for (const feedback of result.feedback) {
      const card = item("article", "feedback-card");
      const heading = item("strong", "", feedback.kind === "review"
        ? (t("reviewState")[feedback.state] || t("feedback"))
        : feedback.kind === "line" ? `${feedback.path}:${feedback.line}` : t("feedback"));
      card.append(heading, item("small", "", ` ${feedback.author} · ${feedback.at || ""}`));
      if (feedback.body) card.append(item("p", "", feedback.body));
      if (feedback.can_apply_suggestion) {
        const apply = item("button", "secondary", t("suggestionTitle"));
        apply.type = "button";
        apply.addEventListener("click", () => openSuggestion(number, feedback.id));
        card.append(apply);
      }
      if (typeof feedback.url === "string" && feedback.url.startsWith("https://github.com/")) {
        const link = item("a", "", "GitHub ↗");
        link.href = feedback.url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        card.append(link);
      }
      $("feedback-list").append(card);
    }
  } catch (error) { $("feedback-status").textContent = error.message; }
}
async function openSuggestion(number, commentId) {
  pendingSuggestion = null;
  $("suggestion-status").textContent = "…";
  $("suggestion-diff").textContent = "";
  $("suggestion-apply").disabled = true;
  $("suggestion-dialog").showModal();
  try {
    const result = await api("/api/pr-suggestion-preview", { number, comment_id: commentId });
    pendingSuggestion = { number, comment_id: commentId, preview_hash: result.preview_hash };
    $("suggestion-diff").textContent = result.diff;
    $("suggestion-status").textContent = "";
    $("suggestion-apply").disabled = false;
  } catch (error) { $("suggestion-status").textContent = error.message; }
}
$("feedback-open").addEventListener("click", openFeedback);
$("suggestion-apply").addEventListener("click", async () => {
  if (!pendingSuggestion) return;
  $("suggestion-apply").disabled = true;
  try {
    await api("/api/pr-suggestion-apply", pendingSuggestion);
    $("suggestion-status").textContent = t("suggestionDone");
    pendingSuggestion = null;
    $("suggestion-dialog").close();
    $("feedback-dialog").close();
    await openFeedback();
  } catch (error) {
    $("suggestion-status").textContent = error.message;
    $("suggestion-apply").disabled = false;
  }
});
async function refreshPrStatus() {
  $("active-pr").hidden = true;
  $("feedback-open").hidden = true;
  const number = new URLSearchParams(location.search).get("pr");
  if (!number) return;
  if (!state.publishing || !/^[1-9]\d*$/.test(number)) {
    clearPrQuery();
    return;
  }
  try {
    const response = await fetch(`/api/pr-status?number=${encodeURIComponent(number)}`, {
      cache: "no-store",
      headers: editorToken ? { "X-Editor-Token": editorToken } : {},
    });
    if (!response.ok) throw new Error(`PR status ${response.status}`);
    const pull = await response.json();
    if (pull.state === "open") {
      $("active-pr").href = pull.url;
      $("active-pr").textContent = t("openPr").replace("{number}", number);
      $("active-pr").hidden = false;
      $("feedback-open").hidden = false;
    } else {
      clearPrQuery();
      status(t(pull.state === "merged" ? "mergedPr" : "closedPr").replace("{number}", number));
    }
  } catch (_) {
    status(t("prStatusError").replace("{number}", number));
  }
}
function item(tag, className, label) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (label !== undefined) element.textContent = label;
  return element;
}
function appendField(
  parent,
  label,
  key,
  value = "",
  options = null,
  multiline = false,
) {
  const wrapper = item("label", "", label);
  const input = options
    ? item("select")
    : item(multiline ? "textarea" : "input");
  input.name = key;
  if (options)
    for (const option of options) {
      const row = item("option", "", option);
      row.value = option;
      input.append(row);
    }
  input.value = value ?? "";
  wrapper.append(input);
  parent.append(wrapper);
}
function view() {
  const result = structuredClone(state.graph);
  if (draftBaseSha && draftBaseSha !== state.sha) return result;
  result.nodes ||= {};
  result.triples ||= [];
  result.workflows ||= {};
  for (const change of draft) {
    if (change.kind === "node") {
      if (change.action === "remove") {
        delete result.nodes[change.id];
        continue;
      }
      result.nodes[change.id] = {
        ...(result.nodes[change.id] || {}),
        type: change.type,
        label: change.label,
        description: change.description,
      };
    } else if (change.kind === "edge") {
      if (change.action === "add")
        result.triples.push({ s: change.s, p: change.p, o: change.o });
      else
        result.triples = result.triples.filter(
          (edge) =>
            !(
              edge.s === change.s &&
              edge.p === change.p &&
              edge.o === change.o
            ),
        );
    } else if (change.kind === "workflow") {
      result.workflows[change.id] = {
        ...(result.workflows[change.id] || {}),
        label: change.label,
        summary: change.summary,
        steps: result.workflows[change.id]?.steps || [],
      };
    } else if (change.kind === "step") {
      const steps = result.workflows[change.workflow]?.steps;
      if (!steps) continue;
      const index = steps.findIndex((step) => step.id === change.id);
      if (change.action === "remove") {
        if (index >= 0) steps.splice(index, 1);
        for (const step of steps)
          step.next = (step.next || []).filter((id) => id !== change.id);
        result.triples = result.triples.filter(
          (edge) => edge.s !== change.id && edge.o !== change.id,
        );
      } else {
        const next = {
          ...(steps[index] || {}),
          id: change.id,
          label: change.label,
          description: change.description,
          next: change.next,
          ...(change.agent ? { agent: change.agent } : {}),
        };
        if (change.agent && !Object.keys(change.agent).length) delete next.agent;
        if (index < 0) {
          const after = steps.find((step) => step.id === change.after);
          if (after) {
            next.next = change.next.length
              ? change.next
              : [...(after.next || [])];
            after.next = [change.id];
          }
          steps.push(next);
        } else steps[index] = next;
      }
    }
  }
  return result;
}
function saveDraft() {
  if (!draft.length || !draftBaseSha) draftBaseSha = state.sha;
  localStorage.setItem(
    "trikedb-review-example",
    JSON.stringify({ sha: draftBaseSha || state.sha, operations: draft }),
  );
  previewHash = "";
  $("change-count").textContent = draft.length;
  $("undo").disabled = $("undo-change").disabled = !draft.length;
  $("redo").disabled = !redoDraft.length;
  $("publish").disabled = true;
  render();
}
function loadDraft() {
  try {
    const saved = JSON.parse(
      localStorage.getItem("trikedb-review-example") || "null",
    );
    if (Array.isArray(saved?.operations)) {
      draft = saved.operations.slice(0, 30);
      draftBaseSha = saved.sha;
    }
  } catch {
    /* ignore malformed browser storage */
  }
  $("change-count").textContent = draft.length;
  $("undo").disabled = $("undo-change").disabled = !draft.length;
  $("redo").disabled = true;
}
function addChange(change) {
  if (draft.length >= 30) {
    status("A draft can contain at most 30 changes.");
    return false;
  }
  draft.push(change);
  redoDraft = [];
  saveDraft();
  return true;
}
function undoChange() {
  if (!draft.length) return;
  redoDraft.push(draft.pop());
  saveDraft();
  if ($("review-dialog").open) $("review-dialog").close();
  status(t("undo"));
}
function redoChange() {
  if (!redoDraft.length || draft.length >= 30) return;
  draft.push(redoDraft.pop());
  saveDraft();
  status(t("redo"));
}
function card(kind, id, label, description, kicker) {
  const element = item("div", "card", "");
  element.tabIndex = 0;
  element.setAttribute("role", "button");
  element.dataset.id = id;
  element.dataset.kind = kind;
  element.append(item("small", "", kicker), item("strong", "", label || id));
  if (description) element.append(item("p", "", description));
  for (const direction of ["in", "out"]) {
    const handle = item("span", `connector ${direction}`);
    handle.dataset.id = id;
    handle.dataset.kind = kind;
    handle.dataset.direction = direction;
    handle.title =
      direction === "out" ? "Drag to connect" : "Drop here to connect";
    element.append(handle);
  }
  element.addEventListener("click", (event) => {
    if (event.target.closest(".connector")) return;
    if (kind === "step" && section === "nodes") {
      const parent = Object.entries(graph.workflows).find(([, workflow]) =>
        workflow.steps?.some((step) => step.id === id),
      );
      if (parent) {
        section = "workflows";
        selected = parent[0];
        render();
      }
    } else openEdit(kind, "update", id);
  });
  element.addEventListener("keydown", (event) => {
    if (event.key === "Enter") element.click();
  });
  return element;
}
function drawConnections(row, connections) {
  if (!row.isConnected) return;
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.classList.add("connection-layer");
  svg.setAttribute("width", row.scrollWidth);
  svg.setAttribute("height", row.scrollHeight);
  svg.setAttribute("viewBox", `0 0 ${row.scrollWidth} ${row.scrollHeight}`);
  const labels = svg.cloneNode(false);
  labels.classList.replace("connection-layer", "connection-label-layer");
  row.prepend(svg);
  row.append(labels);
  if (connections.some((edge) => edge.kind === "step")) {
    const defs = document.createElementNS(svg.namespaceURI, "defs");
    const marker = document.createElementNS(svg.namespaceURI, "marker");
    marker.setAttribute("id", "workflow-arrowhead");
    marker.setAttribute("viewBox", "0 0 10 10");
    marker.setAttribute("markerWidth", "10");
    marker.setAttribute("markerHeight", "10");
    marker.setAttribute("refX", "9");
    marker.setAttribute("refY", "5");
    marker.setAttribute("orient", "auto");
    marker.setAttribute("markerUnits", "userSpaceOnUse");
    const arrow = document.createElementNS(svg.namespaceURI, "path");
    arrow.setAttribute("d", "M 1 1 L 9 5 L 1 9 Z");
    arrow.setAttribute("fill", "#79a6e1");
    marker.append(arrow);
    defs.append(marker);
    svg.append(defs);
  }
  const origin = row.getBoundingClientRect();
  function point(id, direction) {
    const handle = [...row.querySelectorAll(`.connector.${direction}`)].find(
      (el) => el.dataset.id === id,
    );
    if (!handle) return null;
    const box = handle.getBoundingClientRect();
    return {
      x: box.left + box.width / 2 - origin.left,
      y: box.top + box.height / 2 - origin.top,
    };
  }
  for (const edge of connections) {
    const from = point(edge.s, "out"),
      to = point(edge.o, "in");
    if (!from || !to) continue;
    const path = document.createElementNS(svg.namespaceURI, "path");
    const endX = edge.kind === "step" ? to.x - 13 : to.x;
    const bend = Math.max(45, Math.abs(endX - from.x) / 2);
    path.setAttribute(
      "d",
      `M ${from.x} ${from.y} C ${from.x + bend} ${from.y}, ${endX - bend} ${to.y}, ${endX} ${to.y}`,
    );
    path.setAttribute("class", "connection-path");
    if (edge.kind === "step")
      path.setAttribute("marker-end", "url(#workflow-arrowhead)");
    svg.append(path);
    const label = document.createElementNS(svg.namespaceURI, "g");
    label.setAttribute("class", "connection-label");
    const text = document.createElementNS(svg.namespaceURI, "text");
    text.setAttribute("x", (from.x + to.x) / 2);
    text.setAttribute("y", (from.y + to.y) / 2 - 9);
    text.textContent = edge.p;
    label.append(text);
    labels.append(label);
    const bounds = text.getBBox();
    const background = document.createElementNS(svg.namespaceURI, "rect");
    background.setAttribute("x", bounds.x - 5);
    background.setAttribute("y", bounds.y - 3);
    background.setAttribute("width", bounds.width + 10);
    background.setAttribute("height", bounds.height + 6);
    background.setAttribute("rx", 5);
    label.prepend(background);
    label.addEventListener("click", () => {
      if (edge.kind === "step") {
        const step = graph.workflows[selected]?.steps.find(
          (value) => value.id === edge.s,
        );
        if (!step) return;
        addChange({
          kind: "step",
          action: "update",
          workflow: selected,
          id: step.id,
          label: step.label,
          description: step.description || "",
          next: (step.next || []).filter((id) => id !== edge.o),
        });
      } else
        addChange({
          kind: "edge",
          action: "remove",
          s: edge.s,
          p: edge.p,
          o: edge.o,
        });
    });
  }
}
let activeDrag = null;
window.addEventListener("pointerdown", (event) => {
  const handle = event.target.closest?.(".connector.out");
  if (!handle) return;
  event.preventDefault();
  activeDrag = {
    id: handle.dataset.id,
    kind: handle.dataset.kind,
    start: handle.getBoundingClientRect(),
  };
  const overlay = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  overlay.classList.add("drag-layer");
  const line = document.createElementNS(overlay.namespaceURI, "path");
  line.setAttribute("class", "drag-path");
  overlay.append(line);
  document.body.append(overlay);
  activeDrag.overlay = overlay;
  activeDrag.line = line;
});
window.addEventListener("pointermove", (event) => {
  if (!activeDrag) return;
  const box = activeDrag.start;
  const x = box.left + box.width / 2,
    y = box.top + box.height / 2;
  activeDrag.line.setAttribute(
    "d",
    `M ${x} ${y} C ${x + 80} ${y}, ${event.clientX - 80} ${event.clientY}, ${event.clientX} ${event.clientY}`,
  );
});
window.addEventListener("pointerup", (event) => {
  if (!activeDrag) return;
  const source = activeDrag;
  source.overlay.remove();
  activeDrag = null;
  const target = document
    .elementFromPoint(event.clientX, event.clientY)
    ?.closest(".connector.in");
  if (
    !target ||
    (target.dataset.kind !== source.kind &&
      !(source.kind === "step" && target.dataset.kind === "node")) ||
    target.dataset.id === source.id
  )
    return;
  if (source.kind === "step" && target.dataset.kind === "step") {
    const step = graph.workflows[selected]?.steps.find(
      (value) => value.id === source.id,
    );
    if (!step || (step.next || []).includes(target.dataset.id)) return;
    addChange({
      kind: "step",
      action: "update",
      workflow: selected,
      id: step.id,
      label: step.label,
      description: step.description || "",
      next: [...(step.next || []), target.dataset.id],
    });
  } else openEdit("edge", "add", source.id, target.dataset.id);
});
function render() {
  if (!state) return;
  graph = view();
  const workflows = Object.entries(graph.workflows || {});
  const nodes = Object.entries(graph.nodes || {});
  $("workflow-count").textContent = workflows.length;
  $("node-count").textContent = nodes.length;
  $("section-workflows").classList.toggle("active", section === "workflows");
  $("section-nodes").classList.toggle("active", section === "nodes");
  const choices = section === "workflows" ? workflows : nodes;
  const query = $("search").value.toLowerCase().trim();
  const visible = choices.filter(([id, value]) =>
    (id + " " + (value.label || "") + " " + (value.description || ""))
      .toLowerCase()
      .includes(query),
  );
  if (!choices.some(([id]) => id === selected))
    selected = choices[0]?.[0] || null;
  const list = $("list");
  list.replaceChildren();
  for (const [id, value] of visible) {
    const button = item(
      "button",
      "item" + (id === selected ? " active" : ""),
      value.label || id,
    );
    button.append(item("small", "", id));
    button.addEventListener("click", () => {
      selected = id;
      render();
    });
    list.append(button);
  }
  $("crumb").textContent =
    section === "workflows" ? t("workflows") : t("nodesRelations");
  $("map-title").textContent =
    section === "workflows" ? t("processMap") : t("relationMap");
  const current =
    section === "workflows" ? graph.workflows[selected] : graph.nodes[selected];
  $("title").textContent = current?.label || selected || "Nothing selected";
  $("summary").textContent = current?.summary || current?.description || "";
  const canvas = $("canvas");
  canvas.replaceChildren();
  if (!current) {
    canvas.append(item("p", "empty", "Add a workflow or node to start."));
    return;
  }
  if (section === "workflows") {
    const row = item("div", "flow workflow-flow");
    const steps = current.steps || [];
    const predecessors = new Map(steps.map((step) => [step.id, []]));
    for (const step of steps)
      for (const next of step.next || [])
        predecessors.get(next)?.push(step.id);
    const depthCache = new Map();
    const depth = (id, visiting = new Set()) => {
      if (depthCache.has(id)) return depthCache.get(id);
      if (visiting.has(id)) return 0;
      visiting.add(id);
      const value = Math.max(
        0,
        ...(predecessors.get(id) || []).map((prior) => depth(prior, visiting) + 1),
      );
      visiting.delete(id);
      depthCache.set(id, value);
      return value;
    };
    const columns = new Map();
    for (const [index, step] of (current.steps || []).entries()) {
      const wrapper = item("div", "step-wrap");
      wrapper.append(
        card(
          "step",
          step.id,
          step.label,
          step.description,
          `STEP ${index + 1}`,
        ),
      );
      const related = (graph.triples || []).filter(
        (edge) => edge.s === step.id && graph.nodes[edge.o],
      );
      for (const edge of related)
        wrapper.append(
          item(
            "small",
            "step-relation",
            `${edge.p} → ${graph.nodes[edge.o].label || edge.o}`,
          ),
        );
      const connect = item("button", "link-button", t("linkNode"));
      connect.addEventListener("click", () => openEdit("edge", "add", step.id));
      wrapper.append(connect);
      const level = depth(step.id);
      if (!columns.has(level)) columns.set(level, item("div", "flow-column"));
      columns.get(level).append(wrapper);
    }
    for (const level of [...columns.keys()].sort((a, b) => a - b))
      row.append(columns.get(level));
    if (!columns.size) row.append(item("p", "empty", t("noSteps")));
    canvas.append(row);
    const connections = (current.steps || []).flatMap((step) =>
      (step.next || []).map((next) => ({
        s: step.id,
        p: "NEXT_STEP",
        o: next,
        kind: "step",
      })),
    );
    requestAnimationFrame(() => drawConnections(row, connections));
    const edit = item("button", "secondary", t("editWorkflow"));
    edit.style.marginTop = "22px";
    edit.addEventListener("click", () =>
      openEdit("workflow", "update", selected),
    );
    canvas.append(edit);
  } else {
    const row = item("div", "flow");
    const connected = (graph.triples || []).filter(
      (edge) => edge.s === selected || edge.o === selected,
    );
    const measuringCanvas = document.createElement("canvas");
    const measure = measuringCanvas.getContext("2d");
    measure.font = "700 11px system-ui";
    const longestLabel = Math.max(
      0,
      ...connected.map((edge) => measure.measureText(edge.p).width),
    );
    row.style.columnGap = `${Math.max(150, Math.ceil(longestLabel + 30))}px`;
    const stepsById = Object.fromEntries(
      Object.values(graph.workflows || {}).flatMap((workflow) =>
        (workflow.steps || []).map((step) => [step.id, step]),
      ),
    );
    const incoming = [
      ...new Set(
        connected.filter((edge) => edge.o === selected).map((edge) => edge.s),
      ),
    ]
      .filter((id) => graph.nodes[id] || stepsById[id])
      .slice(0, 10);
    const right = [
      ...new Set(connected.filter((edge) => edge.s === selected).map((edge) => edge.o)),
    ]
      .filter((id) => graph.nodes[id] || stepsById[id])
      .slice(0, 20);
    function column(ids, className) {
      const container = item("div", className);
      for (const target of ids) {
        const node = graph.nodes[target] || stepsById[target];
        container.append(
          card(
            graph.nodes[target] ? "node" : "step",
            target,
            node.label,
            node.description,
            node.type || (graph.nodes[target] ? "node" : "process step"),
          ),
        );
      }
      return container;
    }
    if (incoming.length) row.append(column(incoming, "incoming-grid"));
    row.append(
      card(
        "node",
        selected,
        current.label,
        current.description,
        current.type || "node",
      ),
    );
    if (right.length) row.append(column(right, "neighbor-grid"));
    canvas.append(row);
    requestAnimationFrame(() =>
      drawConnections(
        row,
        connected.filter(
          (edge) =>
            (graph.nodes[edge.s] || stepsById[edge.s]) &&
            (graph.nodes[edge.o] || stepsById[edge.o]),
        ),
      ),
    );
    const addEdge = item("button", "secondary", t("connect"));
    addEdge.style.marginTop = "22px";
    addEdge.addEventListener("click", () => openEdit("edge", "add", selected));
    canvas.append(addEdge);
  }
}
function openEdit(kind, action, id = "", target = "") {
  const fields = $("fields");
  fields.replaceChildren();
  $("edit-dialog").classList.toggle("step-editor-dialog", kind === "step" && action === "update");
  const value =
    kind === "workflow"
      ? graph.workflows[id]
      : kind === "node"
        ? graph.nodes[id]
        : kind === "step"
          ? graph.workflows[selected]?.steps.find((step) => step.id === id)
          : null;
  $("edit-title").textContent =
    `${action === "create" ? t("addVerb") : t("editVerb")} ${kind}`;
  $("edit-form").dataset.kind = kind;
  $("edit-form").dataset.action = action;
  $("edit-form").dataset.id = id;
  $("delete-item").hidden =
    action === "create" || !["node", "step"].includes(kind);
  if (kind !== "edge") appendField(fields, t("id"), "id", id);
  if (kind === "workflow") {
    appendField(fields, t("name"), "label", value?.label);
    appendField(fields, t("summary"), "summary", value?.summary, null, true);
  } else if (kind === "step") {
    if (action === "create" && value === undefined) {
      const steps = graph.workflows[selected]?.steps || [];
      if (steps.length)
        appendField(
          fields,
          t("insertAfter"),
          "after",
          steps.at(-1).id,
          steps.map((step) => step.id),
        );
    }
    appendField(fields, t("name"), "label", value?.label);
    appendField(
      fields,
      t("description"),
      "description",
      value?.description,
      null,
      true,
    );
    appendField(fields, t("nextSteps"), "next", (value?.next || []).join(", "));
    const actionSettings = item("details", "action-contract");
    actionSettings.append(item("summary", "", t("actionSettings")),
      item("p", "muted", t("actionHelp")));
    appendField(actionSettings, t("effectsJson"), "affects",
      JSON.stringify(value?.agent?.affects || [], null, 2), null, true);
    appendField(actionSettings, t("executorServer"), "executor_server",
      value?.agent?.executor?.server || "");
    appendField(actionSettings, t("executorTool"), "executor_tool",
      value?.agent?.executor?.tool || "");
    appendField(actionSettings, t("parameterMapJson"), "parameter_map",
      JSON.stringify(value?.agent?.executor?.parameter_map || {}, null, 2), null, true);
    fields.append(actionSettings);
    fields.append(
      item(
        "p",
        "muted",
        "Step connections are checked against the canonical workflow before a PR is created.",
      ),
    );
    if (action === "update") {
      const related = item("section", "step-related");
      related.append(item("h3", "", t("relatedNodes")), item("p", "muted", t("relatedHelp")));
      const linked = (graph.triples || []).filter((edge) => edge.s === id && graph.nodes[edge.o]);
      if (!linked.length) related.append(item("p", "muted", t("noLinkedNodes")));
      for (const edge of linked) {
        const row = item("div", "related-row");
        const detail = item("div");
        detail.append(item("strong", "", graph.nodes[edge.o].label || edge.o), item("small", "", `${edge.p} · ${edge.o}`));
        const open = item("button", "secondary", t("viewNode"));
        open.type = "button";
        open.addEventListener("click", () => {
          $("edit-dialog").close();
          section = "nodes";
          selected = edge.o;
          render();
          openEdit("node", "update", edge.o);
        });
        row.append(detail, open);
        related.append(row);
      }
      const link = item("button", "secondary", t("linkFromStep"));
      link.type = "button";
      link.addEventListener("click", () => {
        $("edit-dialog").close();
        openEdit("edge", "add", id);
      });
      related.append(link);
      fields.append(related);
    }
  } else if (kind === "node") {
    appendField(fields, t("type"), "type", value?.type || "concept");
    appendField(fields, t("name"), "label", value?.label);
    appendField(
      fields,
      t("description"),
      "description",
      value?.description,
      null,
      true,
    );
  } else {
    appendField(fields, t("fromNode"), "s", id);
    const relationTypes = Object.keys(graph.ontology?.predicates || {}).filter(
      (predicate) => !["HAS_STEP", "NEXT_STEP"].includes(predicate),
    );
    appendField(
      fields,
      t("relationship"),
      "p",
      relationTypes[0],
      relationTypes,
    );
    appendField(
      fields,
      t("toNode"),
      "o",
      target,
      Object.keys(graph.nodes || {}),
    );
  }
  $("edit-dialog").showModal();
}
$("history-open").addEventListener("click", async () => {
  const body = $("history-body");
  body.replaceChildren(item("p", "muted", state?.publishing ? "Loading…" : t("historyUnavailable")));
  $("history-dialog").showModal();
  if (!state?.publishing) return;
  try {
    const response = await fetch("/api/history", {
      cache: "no-store",
      headers: editorToken ? { "X-Editor-Token": editorToken } : {},
    });
    if (!response.ok) throw new Error(`History could not be loaded (${response.status})`);
    const rows = (await response.json()).commits;
    body.replaceChildren();
    if (!rows.length) body.append(item("p", "muted", t("historyEmpty")));
    for (const commit of rows) {
      const row = item("article", "history-row");
      const link = item("a", "", commit.message);
      link.href = commit.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      row.append(link, item("small", "", `${commit.date} · ${commit.author} · ${commit.sha.slice(0, 7)}`));
      body.append(row);
    }
  } catch (error) {
    body.replaceChildren(item("p", "error", error.message));
  }
});
$("edit-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const values = Object.fromEntries(new FormData(form));
  const kind = form.dataset.kind;
  const change = { kind, action: form.dataset.action, ...values };
  if (kind === "step") {
    change.workflow = selected;
    change.next = values.next
      .split(",")
      .map((value) => value.trim())
      .filter(Boolean);
    try {
      const previous = graph.workflows[selected]?.steps.find((step) => step.id === change.id)?.agent || {};
      const agent = structuredClone(previous);
      const affects = JSON.parse(values.affects || "[]");
      const parameterMap = JSON.parse(values.parameter_map || "{}");
      if (!Array.isArray(affects) || !parameterMap || Array.isArray(parameterMap)
          || typeof parameterMap !== "object") throw Error();
      if (affects.length) agent.affects = affects;
      else delete agent.affects;
      if (values.executor_server || values.executor_tool) agent.executor = {
        kind: "mcp", server: values.executor_server, tool: values.executor_tool,
        parameter_map: parameterMap,
      };
      else delete agent.executor;
      change.agent = agent;
    } catch {
      status(t("invalidActionJson"));
      return;
    }
  }
  if (!addChange(change)) return;
  $("edit-dialog").close();
  if (kind === "workflow" || kind === "node") selected = change.id;
  render();
  status(t("saved"));
});
$("delete-item").addEventListener("click", () => {
  const form = $("edit-form");
  const kind = form.dataset.kind;
  const id = form.dataset.id;
  if (!addChange({
    kind,
    action: "remove",
    id,
    ...(kind === "step" ? { workflow: selected } : {}),
  })) return;
  $("edit-dialog").close();
  status(t("saved"));
});
async function load() {
  try {
    let response = await fetch("/api/state", {
      cache: "no-store",
      headers: editorToken ? { "X-Editor-Token": editorToken } : {},
    });
    if (response.status === 403) {
      editorToken = prompt("Editor token / 編集用トークン:") || "";
      response = await fetch("/api/state", {
        cache: "no-store",
        headers: editorToken ? { "X-Editor-Token": editorToken } : {},
      });
    }
    if (!response.ok)
      throw new Error(`Graph could not be loaded (${response.status})`);
    state = await response.json();
    $("source-badge").textContent =
      `${state.file} · ${state.publishing ? t("githubBadge") : t("sourceBadge")}`;
    draft = [];
    redoDraft = [];
    loadDraft();
    render();
    status(
      draft.length && draftBaseSha !== state.sha
        ? t("invalidDraft")
        : t("loaded"),
    );
    await refreshPrStatus();
  } catch (error) {
    status(error.message);
  }
}
async function api(path, body) {
  if (state.publishing && !editorToken)
    editorToken =
      prompt("Editor token (kept only until this tab closes):") || "";
  const response = await fetch(path, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(editorToken ? { "X-Editor-Token": editorToken } : {}),
    },
    body: JSON.stringify(body),
  });
  const result = await response.json();
  if (!response.ok)
    throw new Error(result.detail || `Request failed (${response.status})`);
  return result;
}
function proposal() {
  return {
    base_sha: draftBaseSha || state.sha,
    operations: draft,
    source: $("source").value.trim(),
    reason: $("reason").value.trim(),
  };
}
function openReview() {
  if (draft.length) $("pr-success").hidden = true;
  $("operations").replaceChildren(
    ...draft.map((change) =>
      item(
        "p",
        "",
        `${change.action} ${change.kind}: ${change.id || `${change.s} ${change.p} ${change.o}`}`,
      ),
    ),
  );
  $("review-intro").textContent = draft.length
    ? `${draft.length} ${t("changeCount")} ${state.file}`
    : t("noChanges");
  const stale = draft.length && draftBaseSha !== state.sha;
  $("preview").disabled = !draft.length || stale;
  $("publish").disabled = !draft.length || !previewHash || !state.publishing;
  $("review-error").textContent = stale ? t("invalidDraft") : "";
  $("review-dialog").showModal();
}
$("preview").addEventListener("click", async () => {
  $("review-error").textContent = "";
  try {
    const result = await api("/api/preview", proposal());
    previewHash = result.preview_hash;
    $("diff").textContent = result.diff;
    $("diff").hidden = false;
    $("publish").disabled = !state.publishing;
    if (!state.publishing)
      $("review-error").textContent =
        state.demo ? t("workerDemoPreview") : "Local demo: configure a GitHub App and editor token to create a draft PR.";
  } catch (error) {
    $("review-error").textContent = error.message;
  }
});
$("publish").addEventListener("click", async () => {
  $("review-error").textContent = "";
  try {
    const result = await api("/api/pr", {
      ...proposal(),
      preview_hash: previewHash,
    });
    const url = new URL(location.href);
    url.searchParams.set("pr", String(result.number));
    history.replaceState(null, "", url.pathname + url.search + url.hash);
    await refreshPrStatus();
    draft = [];
    redoDraft = [];
    saveDraft();
    $("publish").disabled = true;
    $("preview").disabled = true;
    renderPrSuccess(result.number, result.url);
    $("pr-success").scrollIntoView({ block: "nearest" });
  } catch (error) {
    $("review-error").textContent = error.message;
  }
});
$("pr-success-close").addEventListener("click", () => $("review-dialog").close());
$("discard").addEventListener("click", () => {
  draft = [];
  redoDraft = [];
  saveDraft();
  $("review-dialog").close();
  status("Draft discarded.");
});
$("undo-change").addEventListener("click", undoChange);
$("undo").addEventListener("click", undoChange);
$("redo").addEventListener("click", redoChange);
window.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && activeDrag) {
    activeDrag.overlay.remove();
    activeDrag = null;
    return;
  }
  if (!(event.metaKey || event.ctrlKey) || event.altKey) return;
  const target = event.target;
  if (target?.closest?.("input, textarea, select, [contenteditable]")) return;
  const key = event.key.toLowerCase();
  if (key === "z") {
    event.preventDefault();
    if (event.shiftKey) redoChange();
    else undoChange();
  } else if (key === "y" && event.ctrlKey && !event.shiftKey) {
    event.preventDefault();
    redoChange();
  }
});
for (const name of ["workflows", "nodes"])
  $("section-" + name).addEventListener("click", () => {
    section = name;
    selected = null;
    render();
  });
$("search").addEventListener("input", render);
$("add").addEventListener("click", () => {
  if (section === "nodes") openEdit("node", "create");
  else if (selected) openEdit("step", "create");
  else openEdit("workflow", "create");
});
$("new-workflow").addEventListener("click", () => {
  section = "workflows";
  openEdit("workflow", "create");
});
$("review").addEventListener("click", openReview);
$("review-bottom").addEventListener("click", openReview);
$("reload").addEventListener("click", load);
async function setupStatus() {
  const response = await fetch("/api/setup/status", { cache: "no-store" });
  if (!response.ok) return;
  const result = await response.json();
  $("setup-open").hidden = result.connected || result.demo;
  $("setup-register").disabled = !result.enabled || result.registered;
  if (!result.enabled)
    $("setup-error").textContent =
      "Set PUBLIC_BASE_URL and a random SETUP_TOKEN of at least 24 characters on the server, then restart the container.";
  $("install-link").hidden = !result.install_url;
  if (result.install_url) $("install-link").href = result.install_url;
  if (new URLSearchParams(location.search).get("setup") === "registered") {
    $("setup-dialog").showModal();
    const url = new URL(location.href);
    url.searchParams.delete("setup");
    history.replaceState(null, "", url.pathname + url.search + url.hash);
  }
}
$("setup-open").addEventListener("click", () => $("setup-dialog").showModal());
$("setup-register").addEventListener("click", async () => {
  $("setup-error").textContent = "";
  try {
    const response = await fetch("/api/setup/start", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-Setup-Token": $("setup-token").value,
      },
      body: JSON.stringify({
        repository: $("setup-repo").value.trim(),
        graph_path: $("setup-path").value.trim(),
      }),
    });
    const result = await response.json();
    if (!response.ok)
      throw new Error(result.detail || `Setup failed (${response.status})`);
    const form = item("form");
    form.method = "POST";
    form.action =
      $("setup-owner").value === "personal" ? result.personal_url : result.url;
    const manifest = item("input");
    manifest.type = "hidden";
    manifest.name = "manifest";
    manifest.value = JSON.stringify(result.manifest);
    form.append(manifest);
    document.body.append(form);
    form.submit();
  } catch (error) {
    $("setup-error").textContent = error.message;
  }
});
$("setup-finish").addEventListener("click", async () => {
  $("setup-error").textContent = "";
  try {
    const response = await fetch("/api/setup/finish", {
      method: "POST",
      headers: { "X-Setup-Token": $("setup-token").value },
    });
    const result = await response.json();
    if (!response.ok)
      throw new Error(result.detail || `Setup failed (${response.status})`);
    $("setup-dialog").close();
    await load();
    await setupStatus();
  } catch (error) {
    $("setup-error").textContent = error.message;
  }
});
$("language").addEventListener("click", () => {
  language = language === "ja" ? "en" : "ja";
  localStorage.setItem("trikedb-review-language", language);
  translatePage();
});
for (const button of document.querySelectorAll("[data-close]"))
  button.addEventListener("click", () => $(button.dataset.close).close());
translatePage();
load();
setupStatus();
fetch("/api/meta", { cache: "no-store" })
  .then((response) => response.json())
  .then((metadata) => {
    $("version").textContent = `TrikeDB v${metadata.version}`;
  })
  .catch(() => {
    $("version").textContent = "TrikeDB";
  });
