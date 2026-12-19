import {
  createRelatedNodeOperations,
  isMcpServer,
  nodeTypeChoices,
  relationChoices,
  relationLabel,
  suggestedNodeType,
} from "/editor-domain.js";
import { unzipSync } from "/libs/fflate.js";

const NODE_TYPE_LABELS = {
  concept: "typeConcept", service: "typeService", system: "typeSystem",
  application: "typeApplication", database: "typeDatabase", schema: "typeSchema",
  table: "typeTable", view: "typeView", dataset: "typeDataset",
  source: "typeSource", document: "typeDocument", repository: "typeRepository",
  rule: "typeRule", workflow: "typeWorkflow", mcp_server: "typeMcpServer",
  playbook: "typePlaybook", skill: "typeSkill",
};

const $ = (id) => document.getElementById(id);
let state,
  graph,
  selected,
  section = "workflows",
  draft = [],
  redoDraft = [],
  pendingNodeRelation = null,
  draftBaseSha = "",
  previewHash = "",
  generatedYamlDraft = "",
  generatedDraftSummary = "",
  generationSourceName = "",
  editorToken = "";
let language =
  localStorage.getItem("trikedb-review-language") ||
  (navigator.language.startsWith("ja") ? "ja" : "en");
const messages = {
  en: {
    workspace: "Edit ontology",
    workspaceFilter: "WORKSPACE",
    reload: "Reload",
    review: "Review changes",
    graphContent: "GRAPH CONTENT",
    explore: "Explore and edit",
    search: "Search names or IDs",
    generateOntology: "Generate ontology from a file (Preview)",
    generateCaps: "AI DRAFT",
    generateHelp: "Upload Markdown, text, CSV, DOCX (Google Docs export), or Excel XLSX. Long documents are split into chunks and can make several model requests. Extracted text is sent to Cloudflare Workers AI and is not stored by this app. Avoid sensitive or personal information.",
    generatePreviewNotice: "Preview feature. Accuracy and completeness are not guaranteed. Check every generated node, relationship, and workflow against the source before adopting it.",
    generateFiles: "Source files",
    chooseFiles: "Choose files",
    noFilesChosen: "No file chosen",
    generateSelectedFiles: "{count} file(s) · {names}",
    close: "Close",
    sections: "Sections",
    editorTokenPrompt: "Editor token (kept only until this tab closes):",
    generateModel: "Model",
    generateRun: "Generate YAML draft",
    useGeneratedDraft: "Review this YAML draft",
    downloadYaml: "Download YAML",
    generateModelNote: "Workers AI includes 10,000 free Neurons per account per day. Usage beyond it requires a Paid plan and is billed.",
    generateNoFiles: "Choose at least one supported file.",
    generateExistingDraft: "Review or discard the current editor changes before generating a file draft.",
    generateFileType: "Supported files: .md, .txt, .csv, .docx, .xlsx",
    generateSummary: "Added {predicates} predicates, {nodes} nodes, {triples} relationships, and {workflows} workflows with {model}.",
    generateBusy: "Reading files and generating a draft…",
    generateLimit: "Files must total at most 5 MB and extracted text must stay under 20,000 characters.",
    generateFailed: "Could not generate a YAML draft.",
    generateEmptyResponse: "The AI model returned no text, so YAML validation did not run. Retry or switch to the larger model.",
    generateResponseFields: "Response fields",
    generateRepairFailed: "The model could not produce valid TrikeDB YAML after 3 automatic repair attempts. Try the larger model or a shorter source. Details: ",
    generateGraphRepairFailed: "The generated draft still failed graph validation after 3 automatic repair attempts. Try the larger model or a shorter source. Details: ",
    generateDownloadName: "ontology-draft.yaml",
    generateReviewIntro: "AI generated an additive YAML draft. Review the full diff before creating a draft PR.",
    generateCleared: "The AI draft was cleared because you started a manual edit.",
    workflows: "Workflows",
    nodesRelations: "Nodes and relations",
    playbooks: "Playbooks & Skills",
    mcpPlugins: "MCP plugins",
    mcpPluginHelp: "Describe what this MCP is for. Link it to a workflow step to make all tools from its trusted MCP connection available to the agent.",
    mcpPluginEmpty: "No MCP plugins yet. Add a server node with a clear purpose.",
    addMcpServer: "+ Add MCP plugin",
    editMcpServer: "Edit MCP plugin",
    allMcpTools: "The host provides this MCP server's tools at runtime",
    mcpPurpose: "What this plugin is for",
    mcpPurposeMissing: "Add a short purpose description to help the agent choose this plugin.",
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
    missingSource: "Enter a source URL or document name.",
    shortReason: "Enter a reason for the change using at least 5 characters.",
    missingChanges: "Add at least one change before previewing.",
    discard: "Discard changes",
    preview: "1. Preview YAML diff",
    publish: "2. Create draft PR",
    prCreated: "Draft PR #{number} created",
    prCreatedDetail: "The proposal is ready for review. The canonical graph changes only after the PR is merged.",
    prCreatedOpen: "Open PR ↗",
    prCreatedClose: "Close",
    processMap: "Process map",
    relationMap: "Relationship map",
    editWorkflow: "Edit workflow details",
    connect: "+ Connect a relationship",
    remove: "Remove",
    noSteps: "No steps yet. Use + Add to create one.",
    noRelations: "This node has no direct relationships.",
    sourceBadge: "local demo",
    githubBadge: "GitHub main",
    openPr: "PR #{number} under review ↗",
    reviewPrs: "Review graph PRs",
    reviewPrsTitle: "Choose a graph PR to review",
    reviewPrsEmpty: "No open PRs change this graph or its Markdown resources.",
    reviewPrsError: "Could not load reviewable PRs.",
    draftPr: "Draft",
    mcpServerNotRegistered: "server node is missing",
    mcpToolNotRegistered: "tool is not registered",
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
    displayName: "Display name",
    internalId: "Internal ID",
    idHelp: "Generated automatically and kept out of the way.",
    copyMcpId: "Copy plugin ID",
    copiedMcpId: "Plugin ID copied.",
    confirmDisconnectStep: "Disconnect these two workflow steps?",
    mcpIdLabel: "Host connection key",
    typeConcept: "Other concept",
    typeService: "Service / tool",
    typeSystem: "System",
    typeApplication: "Application",
    typeDatabase: "Database",
    typeSchema: "Schema",
    typeTable: "Table",
    typeView: "View",
    typeDataset: "Dataset",
    typeSource: "Data source",
    typeDocument: "Document / procedure",
    typeRepository: "Repository",
    typeRule: "Rule / convention",
    typeWorkflow: "Workflow",
    typeMcpServer: "MCP plugin",
    typePlaybook: "Playbook",
    typeSkill: "Skill",
    resourceSettings: "Markdown resource settings",
    playbookHelp: "Write the guidance here. It is saved as Markdown beside the graph; folders are created automatically. Global Playbooks are delivered before workflow selection. Workflow Playbooks must be linked to a workflow.",
    skillPriorityHelp: "When a step has multiple Skills, they are presented to the agent from highest priority to lowest. Priority does not change the read requirement.",
    playbookFolder: "Folder (relative to this graph)",
    playbookFilename: "Markdown filename",
    playbookPath: "Saved path",
    playbookBody: "Markdown guidance",
    playbookBodyHelp: "One Markdown file is read. Linked files are not loaded automatically.",
    skillHelp: "Skills use the SKILL.md format and must be linked to a workflow step with USES. The step cannot be completed until the agent reads the Skill.",
    playbookContentRequired: "Write the Markdown content before saving.",
    playbookSectionTitle: "Playbooks & Skills",
    playbookSectionHelp: "Create reusable Playbooks and Skills here. Choose a folder, then write the Markdown. Playbook scope and resource paths are stored in the graph.",
    addPlaybook: "+ New Playbook or Skill",
    editPlaybook: "Edit this Playbook",
    playbookScope: "Applies to",
    playbookWorkflowScope: "Workflows connected with READ_PLAYBOOK",
    playbookGlobalScope: "All tasks (global)",
    playbookPriority: "Priority (0–100)",
    invalidPlaybook: "Enter a relative .md path, a whole-number priority from 0 to 100, and a valid filename.",
    workflowPlaybooks: "Markdown Playbooks for this workflow",
    workflowPlaybooksHelp: "Choose existing playbook nodes. Global Playbooks apply automatically and are not selected here.",
    workflowPlaybooksEmpty: "No workflow-scoped Playbook nodes yet. Create one in this tab first.",
    skillLinkHint: "Step Skill · link with USES",
    skillUsedBy: "Required by steps",
    skillUnlinked: "Not linked to a step yet. Open a workflow step and add a USES relationship.",
    priorityShort: "Priority",
    globalScopeSummary: "All tasks · before workflow selection",
    workflowScopeSummary: "Assigned to a workflow",
    mcpServer: "MCP server",
    mcpTool: "Tool",
    mcpToolMissing: "Register tools on an MCP server node first.",
    mcpServerMissing: "No MCP server nodes are registered yet.",
    mcpInputMapping: "Map tool inputs to workflow values",
    inputSource: "Workflow value name",
    noMcpInput: "This tool has no declared inputs.",
    invalidAction: "Check that every affected item has an action and is not duplicated.",
    addMcpTool: "+ Add tool",
    removeMcpTool: "Remove tool",
    addMcpInput: "+ Add input",
    mcpServerHelp: "Describe this plugin's purpose. Its ID is the key the trusted host maps to an MCP connection; creating this node alone does not connect it. Tool names and credentials stay with the host.",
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
      "Protect this Worker with Cloudflare Access before connecting GitHub. Then register a private GitHub App with the minimum repository permissions, install it on the selected repository, and check the connection.",
    setupTokenHelp: "The GitHub App private key is encrypted before storage. Keep this Worker behind a Cloudflare Access policy that allows only intended users.",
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
    relatedNodes: "Things related to this step",
    relatedHelp: "Find something in the graph or catalog and add it here. This can be a service, dataset, document, Playbook, Skill, or MCP plugin. An MCP plugin makes its tools available to the agent.",
    viewNode: "Open node",
    linkFromStep: "+ Add related item",
    noLinkedNodes: "Nothing linked yet. Add an MCP plugin, service, data source, or reference document.",
    relatedMcp: "MCP plugin",
    relatedReference: "Reference",
    relatedData: "Data",
    relatedService: "Service",
    relatedItem: "Related item",
    relationSource: "Adding a link from",
    relationTarget: "Add this item",
    relationMeaning: "How it relates to the step",
    relationUses: "Uses",
    relationDocuments: "Reads as a reference",
    relationNote: "How this step uses or reads it (optional)",
    createAndLinkNode: "+ Create a new item and link it",
    createRelatedItem: "Create a related item",
    createRelatedItemHelp: "Create a service, data source, document, or other graph item. It will be linked to this step when you save.",
    workerDemoPreview: "This demo previews the YAML diff. Configure GitHub authentication to publish a draft PR.",
  },
  ja: {
    workspace: "オントロジーを編集",
    workspaceFilter: "ワークスペース",
    reload: "再読込",
    review: "変更を確認",
    graphContent: "グラフの内容",
    explore: "追加・編集",
    search: "名前・IDで検索",
    generateOntology: "ファイルからオントロジーを生成（プレビュー）",
    generateCaps: "AIの下書き",
    generateHelp: "Markdown、テキスト、CSV、DOCX（Google Docsからエクスポート）、Excel XLSXをアップロードできます。長い文書は分割して処理するため、モデルを複数回呼び出すことがあります。抽出したテキストはCloudflare Workers AIに送信され、このアプリには保存されません。機密情報や個人情報は含めないでください。",
    generatePreviewNotice: "プレビュー機能です。生成内容の正確性・網羅性は保証されません。採用前に、生成されたノード・関係・ワークフローを元ファイルと照合してください。",
    generateFiles: "元ファイル",
    chooseFiles: "ファイルを選択",
    noFilesChosen: "選択されていません",
    generateSelectedFiles: "{count}件のファイル · {names}",
    close: "閉じる",
    sections: "セクション",
    editorTokenPrompt: "編集用トークン（このタブを閉じるまで保持）:",
    generateModel: "モデル",
    generateRun: "YAML案を生成",
    useGeneratedDraft: "このYAML案をレビュー",
    downloadYaml: "YAMLをダウンロード",
    generateModelNote: "Workers AIにはアカウントごとに1日10,000 Neuronsの無料枠があります。超過分はPaidプランで課金されます。",
    generateNoFiles: "対応ファイルを1つ以上選んでください。",
    generateExistingDraft: "ファイルから生成する前に、編集中の変更をレビューするか破棄してください。",
    generateFileType: "対応形式：.md、.txt、.csv、.docx、.xlsx",
    generateSummary: "{model}で、述語{predicates}件、ノード{nodes}件、関係{triples}件、ワークフロー{workflows}件を追加しました。",
    generateBusy: "ファイルを読み取り、YAML案を生成しています…",
    generateLimit: "ファイル合計は5 MB以下、抽出テキストは20,000文字以下にしてください。",
    generateFailed: "YAML案を生成できませんでした。",
    generateEmptyResponse: "AIモデルから文章が返らず、YAML形式の検証前に停止しました。もう一度試すか、大きいモデルに切り替えてください。",
    generateResponseFields: "応答フィールド",
    generateRepairFailed: "3回自動修正しましたが、TrikeDB YAML形式にできませんでした。大きいモデルか、短い文書を試してください。詳細: ",
    generateGraphRepairFailed: "3回自動修正しましたが、グラフの検証を通過できませんでした。大きいモデルか、短い文書を試してください。詳細: ",
    generateDownloadName: "ontology-draft.yaml",
    generateReviewIntro: "AIが追加用のYAML案を作成しました。ドラフトPRの前に差分全体を確認してください。",
    generateCleared: "手動編集を始めたため、AIのYAML案をクリアしました。",
    workflows: "ワークフロー",
    nodesRelations: "ノード・関係",
    playbooks: "Playbook・Skill",
    mcpPlugins: "MCPプラグイン",
    mcpPluginHelp: "MCPプラグインの用途を登録します。工程に紐付けると、信頼済み接続先にある全ツールをエージェントが選べます。",
    mcpPluginEmpty: "MCPプラグインはまだありません。用途が分かる名前と説明で追加してください。",
    addMcpServer: "＋MCPプラグインを追加",
    editMcpServer: "MCPプラグインを編集",
    allMcpTools: "実際のツール一覧は信頼済みホストから実行時に取得します",
    mcpPurpose: "このプラグインでできること",
    mcpPurposeMissing: "エージェントが選べるように、このプラグインの用途を書いてください。",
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
    missingSource: "出典URLまたは資料名を入力してください。",
    shortReason: "変更理由を5文字以上で入力してください。",
    missingChanges: "プレビューする変更がありません。先にノードや関係を編集してください。",
    discard: "変更を破棄",
    preview: "① YAML差分を確認",
    publish: "② ドラフトPRを作成",
    prCreated: "ドラフトPR #{number}を作成しました！",
    prCreatedDetail: "レビュー用の提案を作成しました。正本グラフへの反映にはPRのマージが必要です。",
    prCreatedOpen: "PRを開く ↗",
    prCreatedClose: "閉じる",
    processMap: "工程の流れ",
    relationMap: "関係のマップ",
    editWorkflow: "ワークフローの概要を編集",
    connect: "＋関係を追加",
    remove: "解除",
    noSteps: "工程がありません。＋追加で作成できます。",
    noRelations: "このノードには直接の関係がありません。",
    sourceBadge: "ローカルの例",
    githubBadge: "GitHub正本",
    openPr: "レビュー中のPR #{number} ↗",
    reviewPrs: "グラフのPRをレビュー",
    reviewPrsTitle: "レビューするグラフPRを選択",
    reviewPrsEmpty: "このグラフまたは関連Markdownを変更するopen PRはありません。",
    reviewPrsError: "レビュー対象のPRを取得できませんでした。",
    draftPr: "ドラフト",
    mcpServerNotRegistered: "サーバーノード未登録",
    mcpToolNotRegistered: "未登録ツール",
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
    displayName: "画面に表示する名前",
    internalId: "内部ID",
    idHelp: "内部IDは自動生成されます。ここで入力する必要はありません。",
    copyMcpId: "プラグインIDをコピー",
    copiedMcpId: "プラグインIDをコピーしました。",
    confirmDisconnectStep: "この2つの工程の接続を解除しますか？",
    mcpIdLabel: "ホスト接続用キー",
    typeConcept: "その他の概念",
    typeService: "サービス・ツール",
    typeSystem: "システム",
    typeApplication: "アプリケーション",
    typeDatabase: "データベース",
    typeSchema: "スキーマ",
    typeTable: "テーブル",
    typeView: "ビュー",
    typeDataset: "データセット",
    typeSource: "データソース",
    typeDocument: "文書・手順書",
    typeRepository: "リポジトリ",
    typeRule: "規約・ルール",
    typeWorkflow: "ワークフロー",
    typeMcpServer: "MCPプラグイン",
    typePlaybook: "Playbook",
    typeSkill: "Skill",
    resourceSettings: "Markdownリソースの設定",
    playbookHelp: "指針の本文をここに書きます。Markdownとして保存し、フォルダも自動作成します。globalはワークフロー選択前に全タスクへ渡されます。個別の指針はワークフローに紐づけます。",
    playbookFolder: "保存先フォルダ（グラフからの相対パス）",
    playbookFilename: "Markdownファイル名",
    playbookPath: "保存されるパス",
    playbookBody: "指針の本文（Markdown）",
    playbookBodyHelp: "読み込むのはこのMarkdownファイルです。リンク先の別ファイルは自動では読み込みません。",
    skillHelp: "SkillはSKILL.md形式で保存し、工程からUSES関係で接続します。エージェントがSkillを読むまで、その工程は完了できません。",
    playbookContentRequired: "Markdown本文を入力してください。",
    playbookSectionTitle: "Playbook・Skillの管理",
    playbookSectionHelp: "再利用するPlaybookとSkillを作成します。保存先フォルダを選び、Markdown本文を書きます。Playbookの適用範囲とファイルパスはグラフに記録します。",
    addPlaybook: "＋Playbook・Skillを作成",
    editPlaybook: "このPlaybookを編集",
    playbookScope: "適用範囲",
    playbookWorkflowScope: "READ_PLAYBOOKで接続したワークフロー",
    playbookGlobalScope: "すべてのタスク（共通）",
    playbookPriority: "優先度（0〜100）",
    skillPriorityHelp: "同じ工程に複数のSkillがある場合、高い順にエージェントへ提示します。優先度は読み取り必須条件を変えません。",
    invalidPlaybook: "グラフからの相対.mdパス、0〜100の整数の優先度、有効なファイル名を入力してください。",
    workflowPlaybooks: "このワークフローに適用するPlaybook",
    workflowPlaybooksHelp: "既存のPlaybookノードを選びます。globalのPlaybookは全タスクに自動適用されるため、ここでは選びません。",
    workflowPlaybooksEmpty: "工程別のPlaybookはまだありません。先にこのタブで作成してください。",
    skillLinkHint: "工程用Skill · USES関係で接続",
    skillUsedBy: "利用する工程",
    skillUnlinked: "まだ工程に接続されていません。ワークフローの工程を開き、USES関係を追加してください。",
    priorityShort: "優先度",
    globalScopeSummary: "全タスク共通・ワークフロー選択前",
    workflowScopeSummary: "ワークフローに紐づけて適用",
    mcpServer: "MCPサーバー",
    mcpTool: "使うツール",
    mcpToolMissing: "先にMCPサーバーノードでツールを登録してください。",
    mcpServerMissing: "MCPサーバーノードがまだ登録されていません。",
    mcpInputMapping: "ツールの入力と工程の値を対応づける",
    inputSource: "工程から渡す値の名前",
    noMcpInput: "このツールに入力項目は登録されていません。",
    invalidAction: "変更対象ごとに操作を選び、重複がないか確認してください。",
    addMcpTool: "＋ツールを追加",
    removeMcpTool: "ツールを削除",
    addMcpInput: "＋入力項目を追加",
    mcpServerHelp: "このプラグインの用途を書きます。このIDを信頼済みホスト側でMCP接続先に対応付けます。ノードを作るだけでは接続されません。ツール名と認証情報はホスト側で管理します。",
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
      "GitHubを接続する前に、このWorkerをCloudflare Accessで保護してください。その後、必要最小限の権限を持つ非公開GitHub Appを登録し、対象リポジトリへインストールして接続を確認します。",
    setupTokenHelp: "GitHub Appの秘密鍵は暗号化して保存します。このWorkerは、利用を許可した人だけが通れるCloudflare Accessの内側で使ってください。",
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
    relatedNodes: "この工程に関係するもの",
    relatedHelp: "知識グラフからサービス・データ・文書などを選んで追加します。MCPプラグインを追加すると、そのツールをエージェントが使えるようになります。",
    viewNode: "ノードを開く",
    linkFromStep: "＋関連するものを追加",
    noLinkedNodes: "まだ追加されていません。MCPプラグイン・サービス・データ・参考資料を追加できます。",
    relatedMcp: "MCPプラグイン",
    relatedReference: "参考資料",
    relatedData: "データ",
    relatedService: "サービス",
    relatedItem: "関連項目",
    relationSource: "関連付け元の工程",
    relationTarget: "追加するもの",
    relationMeaning: "この工程との関係",
    relationUses: "この工程で使う",
    relationDocuments: "この工程の参考資料",
    relationNote: "この工程での使い方・読む情報（任意）",
    createAndLinkNode: "＋新しいものを作成して紐付け",
    createRelatedItem: "関連するものを新規作成",
    createRelatedItemHelp: "サービス・データ・文書などを登録します。保存すると、この工程に自動で紐付きます。",
    workerDemoPreview: "このデモではYAML差分を確認できます。ドラフトPRの作成にはGitHub認証の設定が必要です。",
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
  for (const element of document.querySelectorAll("[data-i18n-aria]"))
    element.setAttribute("aria-label", t(element.dataset.i18nAria));
  renderGenerationFileNames();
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
    const response = await fetch(withWorkspace(`/api/pr-feedback?number=${number}`), {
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
async function openReviewablePrs() {
  const body = $("review-prs-list");
  body.replaceChildren();
  $("review-prs-status").textContent = "…";
  $("review-prs-dialog").showModal();
  try {
    const response = await fetch(withWorkspace("/api/reviewable-prs"), {
      cache: "no-store",
      headers: editorToken ? { "X-Editor-Token": editorToken } : {},
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || t("reviewPrsError"));
    const pulls = result.pull_requests || [];
    $("review-prs-status").textContent = pulls.length ? "" : t("reviewPrsEmpty");
    for (const pull of pulls) {
      const row = item("article", "review-pr-row");
      const select = item("button", "secondary", `#${pull.number} · ${pull.title}`);
      select.type = "button";
      select.addEventListener("click", async () => {
        const url = new URL(location.href);
        url.searchParams.set("pr", String(pull.number));
        history.replaceState(null, "", url.pathname + url.search + url.hash);
        $("review-prs-dialog").close();
        await refreshPrStatus();
        await openFeedback();
      });
      const detail = `${pull.author} · ${pull.head_repository || "fork"}${pull.draft ? ` · ${t("draftPr")}` : ""} · ${pull.updated_at || ""}`;
      const link = item("a", "review-pr-link", "GitHub ↗");
      link.href = pull.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      row.append(select, item("small", "", detail), link);
      body.append(row);
    }
  } catch (error) { $("review-prs-status").textContent = error.message; }
}
async function openSuggestion(number, commentId) {
  pendingSuggestion = null;
  $("suggestion-status").textContent = "…";
  $("suggestion-diff").textContent = "";
  $("suggestion-apply").disabled = true;
  $("suggestion-dialog").showModal();
  try {
    const result = await api(withWorkspace("/api/pr-suggestion-preview"), { number, comment_id: commentId });
    pendingSuggestion = { number, comment_id: commentId, preview_hash: result.preview_hash };
    $("suggestion-diff").textContent = result.diff;
    $("suggestion-status").textContent = "";
    $("suggestion-apply").disabled = false;
  } catch (error) { $("suggestion-status").textContent = error.message; }
}
$("feedback-open").addEventListener("click", openFeedback);
$("review-prs-open").addEventListener("click", openReviewablePrs);
$("suggestion-apply").addEventListener("click", async () => {
  if (!pendingSuggestion) return;
  $("suggestion-apply").disabled = true;
  try {
    await api(withWorkspace("/api/pr-suggestion-apply"), pendingSuggestion);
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
    const response = await fetch(withWorkspace(`/api/pr-status?number=${encodeURIComponent(number)}`), {
      cache: "no-store",
      headers: editorToken ? { "X-Editor-Token": editorToken } : {},
    });
    if (!response.ok) throw new Error(`PR status ${response.status}`);
    const pull = await response.json();
    if (pull.state === "open") {
      $("active-pr").href = pull.url;
      $("active-pr").textContent = t("openPr").replace("{number}", number);
      $("active-pr").hidden = false;
      $("feedback-open").hidden = state.github_features?.feedback === false;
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
      const optionValue = typeof option === "string" ? option : option.value;
      const optionLabel = typeof option === "string" ? option : option.label;
      const row = item("option", "", optionLabel);
      row.value = optionValue;
      input.append(row);
    }
  input.value = value ?? "";
  wrapper.append(input);
  parent.append(wrapper);
  return input;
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
        result.triples = result.triples.filter(edge => edge.s !== change.id && edge.o !== change.id);
        continue;
      }
      const previousType = result.nodes[change.id]?.type;
      const node = {
        ...(result.nodes[change.id] || {}),
        type: change.type,
        label: change.label,
        description: change.description,
      };
      if (change.type === "playbook") {
        node.path = change.path;
        node.priority = change.priority;
        if (change.scope === "global") node.scope = "global";
        else delete node.scope;
      } else if (change.type === "skill") {
        node.path = change.path;
        node.priority = change.priority ?? 0;
        delete node.scope;
      } else if (change.type === "mcp_server") {
        delete node.tools;
        delete node.path;
        delete node.priority;
        delete node.scope;
      } else if (["playbook", "skill"].includes(previousType)) {
        delete node.path;
        delete node.priority;
        delete node.scope;
      }
      result.nodes[change.id] = node;
    } else if (change.kind === "edge") {
      if (change.action === "add")
        result.triples.push({ s: change.s, p: change.p, o: change.o, ...(change.note ? { note: change.note } : {}) });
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
      if (Array.isArray(change.playbooks)) {
        const predicates = ["READ_PLAYBOOK", "HAS_PLAYBOOK"];
        result.triples = result.triples.filter(edge => !(edge.s === change.id && predicates.includes(edge.p)));
        const predicate = Object.hasOwn(result.ontology?.predicates || {}, "READ_PLAYBOOK")
          ? "READ_PLAYBOOK"
          : "HAS_PLAYBOOK";
        for (const playbookId of change.playbooks)
          result.triples.push({ s: change.id, p: predicate, o: playbookId });
      }
    } else if (change.kind === "step") {
      const steps = result.workflows[change.workflow]?.steps;
      if (!steps) continue;
      const index = steps.findIndex((step) => step.id === change.id);
      if (change.action === "remove") {
        if (index >= 0) steps.splice(index, 1);
        delete result.nodes[change.id];
        for (const step of steps)
          step.next = (step.next || []).filter((id) => id !== change.id);
        result.triples = result.triples.filter(
          (edge) => edge.s !== change.id && edge.o !== change.id,
        );
      } else {
        const existingStep = index >= 0 ? steps[index] : null;
        const next = {
          id: change.id,
          next: Array.isArray(change.next)
            ? change.next
            : Array.isArray(existingStep?.next)
              ? existingStep.next
              : typeof existingStep?.next === "string"
                ? [existingStep.next]
                : [],
        };
        const node = {
          ...(result.nodes[change.id] || {}),
          type: "process_step",
          label: change.label,
          description: change.description || "",
        };
        if (change.agent && Object.keys(change.agent).length) node.agent = change.agent;
        else if (change.agent) delete node.agent;
        result.nodes[change.id] = node;
        if (index < 0) {
          if (!Array.isArray(next.next)) next.next = [];
          steps.push(next);
        } else steps[index] = next;
      }
    }
  }
  for (const workflow of Object.values(result.workflows))
    for (const step of workflow.steps || []) {
      const node = result.nodes[step.id] || {};
      for (const key of ["label", "description", "agent"])
        if (node[key] !== undefined) step[key] = node[key];
    }
  return result;
}
function saveDraft() {
  if (!draft.length || !draftBaseSha) draftBaseSha = state.sha;
  localStorage.setItem(
    draftStorageKey(),
    JSON.stringify({
      sha: draftBaseSha || state.sha,
      operations: draft,
      generated_yaml: generatedYamlDraft,
      generated_summary: generatedDraftSummary,
      generation_source_name: generationSourceName,
      source: $("source").value,
      reason: $("reason").value,
    }),
  );
  clearPreview();
  $("change-count").textContent = generatedYamlDraft ? 1 : draft.length;
  $("undo").disabled = $("undo-change").disabled = !draft.length;
  $("redo").disabled = !redoDraft.length;
  $("publish").disabled = true;
  render();
}
function loadDraft() {
  try {
    const saved = JSON.parse(
      localStorage.getItem(draftStorageKey()) ||
        (state?.workspace ? "null" : localStorage.getItem("trikedb-review-example")) ||
        "null",
    );
    if (Array.isArray(saved?.operations)) {
      draft = saved.operations.slice(0, 30);
      draftBaseSha = saved.sha;
    }
    generatedYamlDraft = typeof saved?.generated_yaml === "string" ? saved.generated_yaml : "";
    generatedDraftSummary = typeof saved?.generated_summary === "string" ? saved.generated_summary : "";
    generationSourceName = typeof saved?.generation_source_name === "string" ? saved.generation_source_name : "";
    $("source").value = saved?.source || "";
    $("reason").value = saved?.reason || "";
  } catch {
    /* ignore malformed browser storage */
  }
  $("change-count").textContent = generatedYamlDraft ? "1" : draft.length;
  $("undo").disabled = $("undo-change").disabled = !draft.length;
  $("redo").disabled = true;
}
function draftStorageKey() {
  return `trikedb-review-example:${state?.workspace || "default"}`;
}
function addChanges(changes) {
  if (draft.length + changes.length > 30) {
    status("A draft can contain at most 30 changes.");
    return false;
  }
  if (generatedYamlDraft) {
    generatedYamlDraft = "";
    generatedDraftSummary = "";
    status(t("generateCleared"));
  }
  draft.push(...changes);
  redoDraft = [];
  saveDraft();
  return true;
}
function addChange(change) { return addChanges([change]); }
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
  if (kind === "step") {
    // Step capabilities are ordinary graph relationships. Keep legacy
    // agent.executor / agent.tools fields out of the current editor UI.
  } else if (kind === "node" && graph.nodes[id]?.type === "playbook") {
    const playbook = graph.nodes[id];
    element.append(item("span", "card-badge", playbook.scope === "global"
      ? `Global Playbook · priority ${playbook.priority ?? 0}`
      : `Markdown Playbook · priority ${playbook.priority ?? 0}`));
  } else if (kind === "node" && graph.nodes[id]?.type === "skill") {
    element.append(item("span", "card-badge", "Required SKILL.md"));
  } else if (kind === "node" && isMcpServer(graph.nodes[id])) {
    element.append(item("span", "card-badge", t("allMcpTools")));
  }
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
    const bend = Math.max(32, Math.min(110, (endX - from.x) * 0.42));
    const route = `M ${from.x} ${from.y} C ${from.x + bend} ${from.y}, ${endX - bend} ${to.y}, ${endX} ${to.y}`;
    path.setAttribute("d", route);
    path.setAttribute("class", edge.kind === "step" ? "connection-path step-connection" : "connection-path");
    if (edge.kind === "step") {
      path.setAttribute("marker-end", "url(#workflow-arrowhead)");
      path.setAttribute("tabindex", "0");
      path.setAttribute("role", "button");
      path.setAttribute("aria-label", t("confirmDisconnectStep"));
      const disconnect = () => {
        if (!window.confirm(t("confirmDisconnectStep"))) return;
        const step = graph.workflows[selected]?.steps.find((value) => value.id === edge.s);
        if (!step) return;
        addChange({
          kind: "step", action: "update", workflow: selected, id: step.id,
          label: step.label, description: step.description || "",
          next: (step.next || []).filter((nextId) => nextId !== edge.o),
        });
      };
      path.addEventListener("click", disconnect);
      path.addEventListener("keydown", (event) => {
        if (event.key === "Enter" || event.key === " ") {
          event.preventDefault();
          disconnect();
        }
      });
    }
    svg.append(path);
    if (edge.kind === "step") continue;
    const label = document.createElementNS(svg.namespaceURI, "g");
    label.setAttribute("class", "connection-label");
    const text = document.createElementNS(svg.namespaceURI, "text");
    text.setAttribute("x", (from.x + to.x) / 2);
    text.setAttribute("y", (from.y + to.y) / 2 - 9);
    text.textContent = relationLabel(edge.p, language, graph.ontology);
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
  const allNodes = Object.entries(graph.nodes || {});
  const nodes = allNodes.filter(([, node]) => !["playbook", "skill", "mcp_server"].includes(node.type));
  const playbooks = allNodes.filter(([, node]) => ["playbook", "skill"].includes(node.type));
  const mcpPlugins = allNodes.filter(([, node]) => node.type === "mcp_server");
  $("workflow-count").textContent = workflows.length;
  $("node-count").textContent = nodes.length;
  $("playbook-count").textContent = playbooks.length;
  $("mcp-count").textContent = mcpPlugins.length;
  $("section-workflows").classList.toggle("active", section === "workflows");
  $("section-nodes").classList.toggle("active", section === "nodes");
  $("section-playbooks").classList.toggle("active", section === "playbooks");
  $("section-mcp").classList.toggle("active", section === "mcp");
  $("new-workflow").hidden = section !== "workflows";
  $("add").hidden = section === "playbooks";
  $("add").textContent = section === "mcp" ? t("addMcpServer") : t("add");
  const choices = section === "workflows" ? workflows : section === "playbooks" ? playbooks : section === "mcp" ? mcpPlugins : nodes;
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
  $("crumb").textContent = section === "workflows" ? t("workflows") : section === "playbooks" ? t("playbooks") : section === "mcp" ? t("mcpPlugins") : t("nodesRelations");
  $("map-title").textContent = section === "workflows" ? t("processMap") : section === "playbooks" ? t("playbookSectionTitle") : section === "mcp" ? t("mcpPlugins") : t("relationMap");
  const current = section === "workflows" ? graph.workflows[selected] : graph.nodes[selected];
  $("title").textContent = current?.label || selected || "Nothing selected";
  $("summary").textContent = current?.summary || current?.description || "";
  const canvas = $("canvas");
  canvas.replaceChildren();
  if (!current) {
    if (section === "playbooks") {
      canvas.append(item("h3", "", t("playbookSectionTitle")), item("p", "muted", t("playbookSectionHelp")));
      const create = item("button", "primary", t("addPlaybook"));
      create.addEventListener("click", () => openEdit("node", "create"));
      canvas.append(create);
    } else if (section === "mcp") {
      canvas.append(item("h3", "", t("mcpPlugins")), item("p", "muted", t("mcpPluginHelp")), item("p", "empty", t("mcpPluginEmpty")));
    } else canvas.append(item("p", "empty", "Add a workflow or node to start."));
    return;
  }
  if (section === "mcp") {
    const details = item("section", "playbook-detail mcp-plugin-detail");
    details.append(item("p", "muted", t("mcpPluginHelp")));
    details.append(item("h3", "", t("mcpPurpose")), item("p", "", current.description || t("mcpPurposeMissing")));
    const idRow = item("div", "mcp-id-row");
    const idInfo = item("div", "mcp-id-info");
    idInfo.append(item("small", "", t("mcpIdLabel")), item("code", "mcp-id-value", selected));
    const copyId = item("button", "secondary", t("copyMcpId"));
    copyId.classList.add("mcp-copy-id");
    copyId.type = "button";
    copyId.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(selected);
        status(t("copiedMcpId"));
      } catch {
        window.prompt(t("mcpIdLabel"), selected);
      }
    });
    idRow.append(idInfo, copyId);
    details.append(idRow);
    details.append(item("p", "muted mcp-runtime-note", t("allMcpTools")));
    const edit = item("button", "secondary", t("editMcpServer"));
    edit.type = "button";
    edit.addEventListener("click", () => openEdit("node", "update", selected, "", "mcp_server"));
    details.append(edit);
    canvas.append(details);
  } else if (section === "playbooks") {
    const details = item("section", "playbook-detail");
    details.append(item("p", "muted", t("playbookSectionHelp")));
    const scope = current.type === "skill"
      ? t("skillLinkHint")
      : current.scope === "global" ? t("globalScopeSummary") : t("workflowScopeSummary");
    const priority = `${t("playbookPriority")} ${current.priority ?? 0}`;
    details.append(item("p", "playbook-path", `${current.type} · ${scope} · ${priority} · ${current.path || "Markdown path missing"}`));
    if (current.type === "skill") {
      const uses = (graph.triples || []).filter(edge => edge.o === selected && edge.p === "USES");
      const steps = uses.map(edge => graph.nodes[edge.s]?.label || edge.s);
      details.append(item("p", "muted", steps.length ? `${t("skillUsedBy")}: ${steps.join(", ")}` : t("skillUnlinked")));
    }
    const body = [...draft].reverse().find(change => change.kind === "node" && change.type === current.type && change.path === current.path && typeof change.content === "string")?.content
      ?? state.markdown_files?.[current.path] ?? "";
    details.append(item("pre", "playbook-markdown-preview", body || t("playbookContentRequired")));
    const actions = item("div", "resource-actions");
    const edit = item("button", "secondary", t("editPlaybook"));
    edit.addEventListener("click", () => openEdit("node", "update", selected, "", current.type));
    actions.append(edit);
    const create = item("button", "primary", t("addPlaybook"));
    create.addEventListener("click", () => openEdit("node", "create"));
    actions.append(create);
    details.append(actions);
    canvas.append(details);
  } else if (section === "workflows") {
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
            `${relationLabel(edge.p, language, graph.ontology)} → ${graph.nodes[edge.o].label || edge.o}${edge.note ? ` · ${edge.note}` : ""}`,
          ),
        );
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
function createStepId(label) {
  const used = new Set([
    ...Object.keys(graph.nodes || {}),
    ...(graph.workflows[selected]?.steps || []).map((step) => step.id),
  ]);
  const base = String(label || "")
    .normalize("NFKD")
    .toLowerCase()
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "") || `step-${crypto.randomUUID().slice(0, 8)}`;
  let candidate = base;
  let suffix = 2;
  while (used.has(candidate)) candidate = `${base}-${suffix++}`;
  return candidate;
}
function openEdit(kind, action, id = "", target = "", preferredType = null) {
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
  $("edit-title").textContent = pendingNodeRelation && kind === "node"
    ? t("createRelatedItem")
    : `${action === "create" ? t("addVerb") : t("editVerb")} ${kind}`;
  $("edit-form").dataset.kind = kind;
  $("edit-form").dataset.action = action;
  $("edit-form").dataset.id = id;
  $("delete-item").hidden =
    action === "create" || !["node", "step"].includes(kind);
  let idField = null;
  if (kind === "node") {
    idField = item("input");
    idField.type = "hidden";
    idField.name = "id";
    idField.value = id || `urn:uuid:${crypto.randomUUID()}`;
    fields.append(idField);
  } else if (kind !== "edge" && kind !== "step") {
    idField = appendField(fields, t("id"), "id", id);
  }
  if (kind === "workflow") {
    appendField(fields, t("name"), "label", value?.label);
    appendField(fields, t("summary"), "summary", value?.summary, null, true);
    const playbooks = Object.entries(graph.nodes || {}).filter(([, node]) => node.type === "playbook" && node.scope !== "global");
    const playbookPredicate = graph.ontology?.predicates?.READ_PLAYBOOK
      ? "READ_PLAYBOOK"
      : graph.ontology?.predicates?.HAS_PLAYBOOK ? "HAS_PLAYBOOK" : null;
    if (playbookPredicate) {
      const section = item("details", "playbook-settings");
      section.append(item("summary", "", t("workflowPlaybooks")), item("p", "muted", t("workflowPlaybooksHelp")));
      const selectedPlaybooks = new Set((graph.triples || []).filter(edge => edge.s === id && ["READ_PLAYBOOK", "HAS_PLAYBOOK"].includes(edge.p)).map(edge => edge.o));
      if (!playbooks.length) section.append(item("p", "muted", t("workflowPlaybooksEmpty")));
      for (const [playbookId, node] of playbooks) {
        const label = item("label", "playbook-choice");
        const checkbox = item("input");
        checkbox.type = "checkbox";
        checkbox.name = "playbooks";
        checkbox.value = playbookId;
        checkbox.checked = selectedPlaybooks.has(playbookId);
        label.append(
          checkbox,
          item("span", "playbook-choice-label", node.label || playbookId),
          item("span", "playbook-choice-priority", `${t("priorityShort")} ${node.priority ?? 0}`),
        );
        section.append(label);
      }
      fields.append(section);
    }
  } else if (kind === "step") {
    appendField(fields, t("name"), "label", value?.label);
    appendField(
      fields,
      t("description"),
      "description",
      value?.description,
      null,
      true,
    );
    if (action === "update") {
      const related = item("section", "step-related");
      related.append(item("h3", "", t("relatedNodes")), item("p", "muted", t("relatedHelp")));
      const linked = (graph.triples || []).filter((edge) => edge.s === id && graph.nodes[edge.o]);
      if (!linked.length) related.append(item("p", "muted", t("noLinkedNodes")));
      for (const edge of linked) {
        const row = item("div", "related-row");
        const detail = item("div");
        const relatedNode = graph.nodes[edge.o];
        const kindLabel = isMcpServer(relatedNode)
          ? t("relatedMcp")
          : ["playbook", "skill"].includes(relatedNode.type)
            ? relatedNode.type === "skill" ? "Skill" : "Playbook"
            : ["document", "reference"].includes(relatedNode.type)
              ? t("relatedReference")
              : ["table", "dataset", "data_source"].includes(relatedNode.type)
                ? t("relatedData")
                : relatedNode.type === "service" ? t("relatedService") : t("relatedItem");
        detail.append(item("strong", "", relatedNode.label || edge.o), item("small", "", kindLabel));
        if (["playbook", "skill"].includes(relatedNode.type)) {
          row.append(detail, item("span", "related-priority", `${t("priorityShort")} ${relatedNode.priority ?? 0}`));
        } else {
          row.append(detail);
        }
        const open = item("button", "secondary", t("viewNode"));
        open.type = "button";
        open.addEventListener("click", () => {
          $("edit-dialog").close();
          const type = graph.nodes[edge.o]?.type;
          section = ["playbook", "skill"].includes(type) ? "playbooks" : type === "mcp_server" ? "mcp" : "nodes";
          selected = edge.o;
          render();
          if (["playbooks", "mcp"].includes(section)) openEdit("node", "update", edge.o, "", graph.nodes[edge.o].type);
          else openEdit("node", "update", edge.o);
        });
        row.append(open);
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
    if (pendingNodeRelation) {
      fields.append(item("p", "muted", t("createRelatedItemHelp")));
      appendField(fields, t("relationMeaning"), "related_predicate", pendingNodeRelation.predicate,
        relationChoices(graph, language));
      appendField(fields, t("relationNote"), "related_note", pendingNodeRelation.note, null, true);
    }
    const resourceChoices = !value && !preferredType && section === "playbooks"
      ? [{ value: "playbook", label: "Playbook" }, { value: "skill", label: "Skill" }]
      : null;
    const relationType = pendingNodeRelation
      ? suggestedNodeType(pendingNodeRelation.predicate)
      : null;
    const initialNodeType = value?.type || preferredType || (resourceChoices ? "playbook" : relationType || "concept");
    const typeOptions = resourceChoices || nodeTypeChoices(graph).map((type) => ({
      value: type,
      label: NODE_TYPE_LABELS[type] ? t(NODE_TYPE_LABELS[type]) : type,
    }));
    const typeField = appendField(fields, t("type"), "type", initialNodeType, typeOptions);
    const nameField = appendField(fields, t("displayName"), "label", value?.label);
    appendField(
      fields,
      t("description"),
      "description",
      value?.description,
      null,
      true,
    );
    const mcpServerSettings = item("p", "muted mcp-server-help", t("mcpServerHelp"));
    mcpServerSettings.hidden = (value?.type || preferredType) !== "mcp_server";
    typeField.addEventListener("input", () => {
      mcpServerSettings.hidden = typeField.value.trim() !== "mcp_server";
    });
    fields.append(mcpServerSettings);
    const initialType = value?.type || preferredType || typeField.value.trim() || "concept";
    const playbook = item("section", "playbook-settings");
    playbook.open = value?.type === "playbook" || preferredType === "playbook";
    const resourceHelp = item("p", "muted", initialType === "skill" ? t("skillHelp") : t("playbookHelp"));
    playbook.append(
      item("h3", "", t("resourceSettings")),
      resourceHelp,
    );
    const defaultPath = initialType === "skill" ? "playbooks/skill/new-skill/SKILL.md" : "playbooks/agents/new-playbook.md";
    const pathParts = (value?.path || defaultPath).split("/");
    const filename = pathParts.pop();
    const folder = appendField(playbook, t("playbookFolder"), "folder", `${pathParts.join("/")}/`);
    const initialFolder = `${pathParts.join("/")}/`;
    let folderEdited = false;
    folder.addEventListener("input", () => { folderEdited = true; });
    const folderList = item("datalist");
    folderList.id = "playbook-folders";
    for (const option of ["playbooks/", "playbooks/skill/", "playbooks/template/"]) {
      const row = item("option");
      row.value = option;
      folderList.append(row);
    }
    folder.setAttribute("list", folderList.id);
    folder.placeholder = "playbooks/skill/";
    playbook.append(folderList);
    const filenameField = appendField(playbook, t("playbookFilename"), "filename", filename);
    filenameField.placeholder = initialType === "skill" ? "SKILL.md" : "my-guidance.md";
    const pathField = appendField(playbook, t("playbookPath"), "path", value?.path || "");
    pathField.readOnly = true;
    const updatePath = () => {
      const folderValue = folder.value.trim().replace(/^\/+/, "");
      const filenameValue = filenameField.value.trim().replace(/^\/+/, "");
      pathField.value = `${folderValue.replace(/\/*$/, "/")}${filenameValue}`;
    };
    folder.addEventListener("input", updatePath);
    filenameField.addEventListener("input", updatePath);
    filenameField.addEventListener("input", () => { filenameField.dataset.userEdited = "true"; });
    nameField.addEventListener("input", () => {
      if (filenameField.dataset.userEdited === "true" || typeField.value === "skill") return;
      const slug = nameField.value.normalize("NFKD")
        .replace(/[\u0300-\u036f]/g, "")
        .replace(/[^A-Za-z0-9_.-]+/g, "-")
        .replace(/^[^A-Za-z]+/, "")
        .replace(/[-_.]+$/, "");
      filenameField.value = `${slug || "guidance"}.md`;
      updatePath();
    });
    appendField(playbook, t("playbookBody"), "content", state.markdown_files?.[value?.path] || "", null, true);
    playbook.lastElementChild.querySelector("textarea").rows = 12;
    playbook.append(item("p", "muted", t("playbookBodyHelp")));
    const scopeSettings = item("div", "playbook-scope-settings");
    appendField(scopeSettings, t("playbookScope"), "scope", value?.scope === "global" ? "global" : "workflow",
      [{ value: "workflow", label: t("playbookWorkflowScope") }, { value: "global", label: t("playbookGlobalScope") }]);
    const priorityField = appendField(playbook, t("playbookPriority"), "priority", value?.priority ?? 0);
    priorityField.type = "number";
    priorityField.min = "0";
    priorityField.max = "100";
    priorityField.step = "1";
    playbook.append(scopeSettings);
    const skillPriorityHelp = item("p", "muted", t("skillPriorityHelp"));
    playbook.append(skillPriorityHelp);
    const updateResourceType = () => {
      const resourceType = typeField.value.trim();
      const isResource = ["playbook", "skill"].includes(resourceType);
      playbook.hidden = !isResource;
      scopeSettings.hidden = resourceType !== "playbook";
      skillPriorityHelp.hidden = resourceType !== "skill";
      resourceHelp.textContent = t(resourceType === "skill" ? "skillHelp" : "playbookHelp");
      filenameField.readOnly = resourceType === "skill";
      if (resourceType === "skill") {
        if (!value && !folderEdited && folder.value === initialFolder) folder.value = "playbooks/skill/new-skill/";
        folder.value = folder.value.replace(/\/*$/, "/");
        filenameField.value = "SKILL.md";
      } else if (filenameField.value === "SKILL.md") {
        if (!value && !folderEdited && folder.value === "playbooks/skill/new-skill/") folder.value = "playbooks/agents/";
        filenameField.value = "guidance.md";
      }
      updatePath();
    };
    typeField.addEventListener("input", updateResourceType);
    if (preferredType) {
      typeField.value = preferredType;
      typeField.closest("label").hidden = true;
      updateResourceType();
    }
    updateResourceType();
    fields.append(playbook);
  } else {
    const sourceStep = graph.workflows[selected]?.steps?.find((step) => step.id === id);
    const sourceLabel = sourceStep?.label || id;
    fields.append(item("p", "muted", `${t("relationSource")}: ${sourceLabel}`));
    if (sourceStep) {
      const source = item("input");
      source.type = "hidden";
      source.name = "s";
      source.value = id;
      fields.append(source);
    } else appendField(fields, t("fromNode"), "s", id);
    const relationOptions = relationChoices(graph, language);
    appendField(
      fields,
      sourceStep ? t("relationMeaning") : t("relationship"),
      "p",
      relationOptions.some((choice) => choice.value === "USES") ? "USES" : relationOptions[0]?.value,
      relationOptions,
    );
    const targets = Object.entries(graph.nodes || {})
      .filter(([nodeId, node]) => nodeId !== id && !["agent_workflow", "process_step"].includes(node.type))
      .map(([nodeId, node]) => ({ value: nodeId, label: `${node.label || nodeId} (${node.type || "node"})` }));
    appendField(fields, sourceStep ? t("relationTarget") : t("toNode"), "o", target, targets);
    if (sourceStep) {
      appendField(fields, t("relationNote"), "note", "", null, true);
      const createNode = item("button", "secondary", t("createAndLinkNode"));
      createNode.type = "button";
      createNode.addEventListener("click", () => {
        pendingNodeRelation = {
          source: id,
          predicate: fields.querySelector('[name="p"]').value,
          note: fields.querySelector('[name="note"]')?.value || "",
          workflow: selected,
        };
        $("edit-dialog").close();
        openEdit("node", "create");
      });
      fields.append(createNode);
    }
  }
  $("edit-dialog").showModal();
}
$("history-open").addEventListener("click", async () => {
  const body = $("history-body");
  body.replaceChildren(item("p", "muted", state?.publishing ? "Loading…" : t("historyUnavailable")));
  $("history-dialog").showModal();
  if (!state?.publishing) return;
  try {
    const response = await fetch(withWorkspace("/api/history"), {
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
  if (kind === "workflow" && (graph.ontology?.predicates?.READ_PLAYBOOK || graph.ontology?.predicates?.HAS_PLAYBOOK)) {
    change.playbooks = [...form.querySelectorAll('input[name="playbooks"]:checked')].map(input => input.value);
  }
  if (kind === "node" && ["playbook", "skill"].includes(values.type)) {
    const priority = Number(values.priority);
    const path = values.path.trim();
    if (!values.content.trim()) {
      status(t("playbookContentRequired"));
      return;
    }
    if (!/^(?!\/)(?!.*(?:^|\/)\.\.(?:\/|$))[A-Za-z0-9_./-]+\.md$/.test(path) ||
        (!Number.isInteger(priority) || priority < 0 || priority > 100) ||
        !/^[A-Za-z0-9_.-]+\.md$/.test(values.filename.trim()) ||
        (values.type === "skill" && values.filename.trim() !== "SKILL.md") ||
        !/^(?!\/)(?!.*(?:^|\/)\.\.(?:\/|$))[A-Za-z0-9_./-]+\/$/.test(values.folder.trim())) {
      status(t("invalidPlaybook"));
      return;
    }
    change.path = path;
    change.priority = priority;
    if (values.type === "playbook") {
      change.scope = values.scope;
    }
    change.content = values.content;
    delete change.folder;
    delete change.filename;
  }
  if (kind === "edge" && values.note?.trim()) change.note = values.note.trim();
  if (kind === "step") {
    change.workflow = selected;
    change.id = form.dataset.action === "create"
      ? createStepId(values.label)
      : form.dataset.id;
    if (form.dataset.action === "update") {
      const existingStep = graph.workflows[selected]?.steps.find(
        (step) => step.id === change.id,
      );
      const next = existingStep?.next;
      change.next = Array.isArray(next) ? next : typeof next === "string" ? [next] : [];
    }
  }
  const linkedNewNodeToStep = kind === "node" && form.dataset.action === "create" && Boolean(pendingNodeRelation);
  if (linkedNewNodeToStep) {
    const relation = {
      source: pendingNodeRelation.source,
      predicate: values.related_predicate || pendingNodeRelation.predicate,
      note: values.related_note || pendingNodeRelation.note,
      workflow: pendingNodeRelation.workflow,
    };
    if (!addChanges(createRelatedNodeOperations(change, relation))) return;
    pendingNodeRelation = null;
    section = "workflows";
    selected = relation.workflow;
  } else if (!addChange(change)) return;
  $("edit-dialog").close();
  if (kind === "workflow" || (kind === "node" && !linkedNewNodeToStep)) selected = change.id;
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
    const url = new URL(location.href);
    const workspace = url.searchParams.get("workspace");
    const stateUrl = workspace
      ? `/api/state?workspace=${encodeURIComponent(workspace)}`
      : "/api/state";
    let response = await fetch(stateUrl, {
      cache: "no-store",
      headers: editorToken ? { "X-Editor-Token": editorToken } : {},
    });
    if (response.status === 403 && state?.auth_mode !== "cloudflare_access") {
      editorToken = prompt(t("editorTokenPrompt")) || "";
      response = await fetch(stateUrl, {
        cache: "no-store",
        headers: editorToken ? { "X-Editor-Token": editorToken } : {},
      });
    }
    if (!response.ok)
      throw new Error(`Graph could not be loaded (${response.status})`);
    state = await response.json();
    if (state.workspaces?.length) {
      const wrap = $("workspace-filter-wrap");
      const select = $("workspace-filter");
      wrap.hidden = false;
      select.replaceChildren(...state.workspaces.map((workspace) => {
        const option = document.createElement("option");
        option.value = workspace.id;
        option.textContent = workspace.label;
        option.selected = workspace.id === state.workspace;
        return option;
      }));
    } else {
      $("workspace-filter-wrap").hidden = true;
    }
    $("review-prs-open").hidden = !state.publishing || state.github_features?.review_prs === false;
    $("source-badge").textContent =
      `${state.file} · ${state.publishing ? t("githubBadge") : t("sourceBadge")}`;
    draft = [];
    redoDraft = [];
    generatedYamlDraft = "";
    generatedDraftSummary = "";
    generationSourceName = "";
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
  if (state.publishing && !editorToken && state.auth_mode !== "cloudflare_access")
    editorToken =
      prompt(t("editorTokenPrompt")) || "";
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
const GENERATION_MAX_FILE_BYTES = 5 * 1024 * 1024;
const GENERATION_MAX_TEXT = 20_000;
function parseXml(bytes, name) {
  const document = new DOMParser().parseFromString(new TextDecoder().decode(bytes), "application/xml");
  if (document.querySelector("parsererror")) throw new Error(`Could not read Excel ${name}`);
  return document;
}
function xmlElements(root, name) {
  return [...root.getElementsByTagName("*")].filter((element) => element.localName === name);
}
function excelCellValue(cell, sharedStrings) {
  const type = cell.getAttribute("t");
  const value = xmlElements(cell, "v")[0]?.textContent ?? "";
  if (type === "s") return sharedStrings[Number(value)] ?? "";
  if (type === "inlineStr") return xmlElements(cell, "is")[0]?.textContent ?? "";
  if (type === "b") return value === "1" ? "TRUE" : "FALSE";
  return value;
}
function columnIndex(reference) {
  const letters = reference.match(/^[A-Z]+/i)?.[0]?.toUpperCase() || "A";
  return [...letters].reduce((value, letter) => value * 26 + letter.charCodeAt(0) - 64, 0) - 1;
}
function extractExcel(arrayBuffer) {
  let expandedBytes = 0;
  let fileCount = 0;
  const files = unzipSync(new Uint8Array(arrayBuffer), {
    filter(entry) {
      fileCount += 1;
      expandedBytes += entry.originalSize;
      if (fileCount > 2_000 || expandedBytes > 10 * 1024 * 1024) {
        throw new Error("Excel workbook expands beyond the 10 MB safety limit");
      }
      return true;
    },
  });
  const get = (path) => files[path] ? parseXml(files[path], path) : null;
  const workbook = get("xl/workbook.xml");
  const relationships = get("xl/_rels/workbook.xml.rels");
  if (!workbook || !relationships) throw new Error("This file is not a supported .xlsx workbook");
  const targets = new Map(xmlElements(relationships, "Relationship").map((entry) => [entry.getAttribute("Id"), entry.getAttribute("Target")]));
  const sharedStringsDoc = get("xl/sharedStrings.xml");
  const sharedStrings = sharedStringsDoc
    ? xmlElements(sharedStringsDoc, "si").map((entry) => xmlElements(entry, "t").map((text) => text.textContent).join(""))
    : [];
  const sheets = [];
  for (const sheet of xmlElements(workbook, "sheet")) {
    const relationId = sheet.getAttribute("r:id") || sheet.getAttributeNS("http://schemas.openxmlformats.org/officeDocument/2006/relationships", "id");
    const target = targets.get(relationId);
    if (!target) continue;
    const path = target.startsWith("/") ? target.slice(1) : `xl/${target.replace(/^\.\//, "")}`;
    const document = get(path);
    if (!document) continue;
    const rows = [];
    for (const row of xmlElements(document, "row")) {
      const cells = [];
      for (const cell of xmlElements(row, "c")) cells[columnIndex(cell.getAttribute("r") || "A1")] = excelCellValue(cell, sharedStrings);
      rows.push(cells.map((value) => String(value ?? "").replace(/[\t\r\n]+/g, " ")).join("\t"));
    }
    sheets.push(`### Sheet: ${sheet.getAttribute("name") || "Sheet"}\n${rows.join("\n")}`);
  }
  if (!sheets.length) throw new Error("No readable sheets were found in the Excel workbook");
  return sheets.join("\n\n");
}
function validateCompressedDocument(arrayBuffer) {
  let expandedBytes = 0;
  let fileCount = 0;
  unzipSync(new Uint8Array(arrayBuffer), {
    filter(entry) {
      fileCount += 1;
      expandedBytes += entry.originalSize;
      if (fileCount > 2_000 || expandedBytes > 10 * 1024 * 1024) {
        throw new Error("DOCX expands beyond the 10 MB safety limit");
      }
      return false;
    },
  });
}
async function extractDocument(file) {
  const extension = file.name.split(".").at(-1).toLowerCase();
  if (!["md", "markdown", "txt", "csv", "docx", "xlsx"].includes(extension)) {
    throw new Error(`${file.name}: ${t("generateFileType")}`);
  }
  if (file.size > GENERATION_MAX_FILE_BYTES) throw new Error(`${file.name}: ${t("generateLimit")}`);
  if (extension === "docx") {
    if (!window.mammoth) throw new Error("DOCX reader did not load");
    const arrayBuffer = await file.arrayBuffer();
    validateCompressedDocument(arrayBuffer);
    const result = await window.mammoth.extractRawText({ arrayBuffer });
    return result.value;
  }
  if (extension === "xlsx") return extractExcel(await file.arrayBuffer());
  return file.text();
}
function openOntologyGenerator() {
  $("generation-error").textContent = "";
  $("generation-result-wrap").hidden = true;
  $("generation-use").hidden = true;
  if (hasDraft()) {
    $("generation-error").textContent = t("generateExistingDraft");
  }
  $("generate-ontology-dialog").showModal();
}
async function loadGeneratorStatus() {
  try {
    const response = await fetch("/api/ontology/generator-status", { cache: "no-store" });
    if (!response.ok) return;
    const result = await response.json();
    $("generate-ontology-open").hidden = !result.enabled;
    if (!result.enabled) return;
    const select = $("generation-model");
    select.replaceChildren(...result.models.map((model) => {
      const option = item("option", "", model.label);
      option.value = model.id;
      option.selected = model.id === result.default_model;
      return option;
    }));
    $("generation-model-note").textContent = t("generateModelNote");
    $("generation-files-note").textContent = t("generateFileType");
  } catch { $("generate-ontology-open").hidden = true; }
}
function renderGenerationFileNames() {
  const names = [...$("generation-files").files].map((file) => file.name);
  $("generation-files-names").textContent = names.length
    ? names.join(", ")
    : t("noFilesChosen");
}
$("generation-files-button").addEventListener("click", () => $("generation-files").click());
$("generate-ontology-open").addEventListener("click", openOntologyGenerator);
$("generation-files").addEventListener("change", () => {
  if (hasDraft()) {
    $("generation-error").textContent = t("generateExistingDraft");
    $("generation-files").value = "";
    renderGenerationFileNames();
    return;
  }
  const files = [...$("generation-files").files];
  $("generation-error").textContent = "";
  $("generation-result-wrap").hidden = true;
  $("generation-use").hidden = true;
  generatedYamlDraft = "";
  generatedDraftSummary = "";
  saveDraft();
  renderGenerationFileNames();
  $("generation-files-note").textContent = files.length
    ? t("generateSelectedFiles")
        .replace("{count}", files.length)
        .replace("{names}", files.map((file) => file.name).join(", "))
    : t("generateFileType");
});
$("generation-run").addEventListener("click", async () => {
  const files = [...$("generation-files").files];
  $("generation-error").textContent = "";
  $("generation-result-wrap").hidden = true;
  $("generation-use").hidden = true;
  if (!files.length) { $("generation-error").textContent = t("generateNoFiles"); return; }
  if (files.length > 10 || files.reduce((sum, file) => sum + file.size, 0) > GENERATION_MAX_FILE_BYTES) {
    $("generation-error").textContent = t("generateLimit");
    return;
  }
  if (hasDraft()) { $("generation-error").textContent = t("generateExistingDraft"); return; }
  const button = $("generation-run");
  button.disabled = true;
  const originalLabel = button.textContent;
  button.textContent = t("generateBusy");
  try {
    const sections = await Promise.all(files.map(async (file) => `--- ${file.name.slice(0, 240)} ---\n${await extractDocument(file)}`));
    const documentText = sections.join("\n\n");
    if (!documentText.trim() || documentText.length > GENERATION_MAX_TEXT) throw new Error(t("generateLimit"));
    const result = await api("/api/ontology/generate", {
      workspace: state.workspace,
      model: $("generation-model").value,
      source_name: files.map((file) => file.name).join(", ").slice(0, 240),
      document_text: documentText,
    });
    generatedYamlDraft = result.yaml;
    generationSourceName = files.map((file) => file.name).join(", ").slice(0, 240);
    const count = result.added || {};
    generatedDraftSummary = t("generateSummary")
      .replace("{predicates}", count.predicates || 0)
      .replace("{nodes}", count.nodes || 0)
      .replace("{triples}", count.triples || 0)
      .replace("{workflows}", count.workflows || 0)
      .replace("{model}", result.model || $("generation-model").value);
    $("source").value = generationSourceName;
    $("reason").value = language === "ja" ? "アップロードした資料からオントロジー案を作成" : "Generate an ontology draft from uploaded files";
    draftBaseSha = state.sha;
    saveDraft();
    $("generation-result-summary").textContent = generatedDraftSummary;
    $("generation-result").textContent = result.yaml;
    $("generation-result-wrap").hidden = false;
    $("generation-use").hidden = false;
    $("change-count").textContent = "1";
  } catch (error) {
    const message = String(error.message || "");
    if (message.includes("Workers AI returned no text")) {
      const responseFields = message.match(/response fields: ([^)]+)\)\. YAML validation did not run\./)?.[1];
      $("generation-error").textContent = `${t("generateEmptyResponse")}${responseFields ? ` (${t("generateResponseFields")}: ${responseFields})` : ""}`;
    } else if (message.includes("Generation failed after 3 format repair attempts")) {
      const detail = message.replace(/^Generation failed after 3 format repair attempts for chunk \d+: /, "");
      const localizedDetail = detail === "Generated triple object must be text"
        ? "トリプルの目的語（o）が文字列ではありません。"
        : detail;
      $("generation-error").textContent = `${t("generateRepairFailed")}${localizedDetail}`;
    } else if (message.includes("Generation failed after 3 graph repair attempts")) {
      const detail = message.replace(/^Generation failed after 3 graph repair attempts: /, "");
      let localizedDetail = detail;
      if (detail.startsWith("Triple subject ")) localizedDetail = "関係の主語が、既存または新規ノード・ワークフロー・ステップにありません。";
      else if (detail.startsWith("Triple object ")) localizedDetail = "関係の目的語が、既存または新規ノード・ワークフロー・ステップ・型付きリテラルにありません。";
      else if (detail.startsWith("Triple predicate ")) localizedDetail = "関係で使った述語が、既存または新規の述語一覧にありません。";
      else if (detail.startsWith("RDF literal value")) localizedDetail = "RDFリテラルの値とトリプルの目的語が一致していません。";
      $("generation-error").textContent = `${t("generateGraphRepairFailed")}${localizedDetail}`;
    } else {
      $("generation-error").textContent = message || t("generateFailed");
    }
  } finally {
    button.disabled = false;
    button.textContent = originalLabel;
  }
});
$("generation-download").addEventListener("click", () => {
  if (!generatedYamlDraft) return;
  const blob = new Blob([generatedYamlDraft], { type: "text/yaml;charset=utf-8" });
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = t("generateDownloadName");
  link.click();
  URL.revokeObjectURL(link.href);
});
$("generation-use").addEventListener("click", () => {
  if (!generatedYamlDraft || draft.length) {
    $("generation-error").textContent = t("generateExistingDraft");
    return;
  }
  draftBaseSha = state.sha;
  $("generate-ontology-dialog").close();
  openReview();
});
function hasDraft() { return Boolean(draft.length || generatedYamlDraft); }
function proposal() {
  return {
    base_sha: draftBaseSha || state.sha,
    operations: draft,
    ...(generatedYamlDraft ? { generated_yaml: generatedYamlDraft } : {}),
    source: $("source").value.trim(),
    reason: $("reason").value.trim(),
    ...(state.workspace ? { workspace: state.workspace } : {}),
  };
}
function validateProposalInputs() {
  if (!hasDraft()) {
    $("review-error").textContent = t("missingChanges");
    return false;
  }
  if (!$("source").value.trim()) {
    $("review-error").textContent = t("missingSource");
    $("source").focus();
    return false;
  }
  if ($("reason").value.trim().length < 5) {
    $("review-error").textContent = t("shortReason");
    $("reason").focus();
    return false;
  }
  return true;
}
function clearPreview() {
  previewHash = "";
  $("diff").textContent = "";
  $("diff").hidden = true;
  $("publish").disabled = true;
}
function saveDraftDetails() {
  if (!state) return;
  localStorage.setItem(
    draftStorageKey(),
    JSON.stringify({
      sha: draftBaseSha || state.sha,
      operations: draft,
      generated_yaml: generatedYamlDraft,
      generated_summary: generatedDraftSummary,
      generation_source_name: generationSourceName,
      source: $("source").value,
      reason: $("reason").value,
    }),
  );
  clearPreview();
}
function withWorkspace(path) {
  if (!state?.workspace) return path;
  const separator = path.includes("?") ? "&" : "?";
  return `${path}${separator}workspace=${encodeURIComponent(state.workspace)}`;
}
$("workspace-filter").addEventListener("change", async (event) => {
  const url = new URL(location.href);
  url.searchParams.set("workspace", event.target.value);
  url.searchParams.delete("pr");
  history.replaceState(null, "", url.pathname + url.search + url.hash);
  await load();
});
function openReview() {
  if (!hasDraft()) clearPreview();
  if (hasDraft()) $("pr-success").hidden = true;
  $("operations").replaceChildren(
    ...(generatedYamlDraft ? [item("p", "", t("generateReviewIntro"))] : draft.map((change) =>
      item(
        "p",
        "",
        `${change.action} ${change.kind}: ${change.id || `${change.s} ${change.p} ${change.o}`}`,
      ),
    )),
  );
  $("review-intro").textContent = generatedYamlDraft
    ? generatedDraftSummary
    : draft.length
    ? `${draft.length} ${t("changeCount")} ${state.file}`
    : t("noChanges");
  const stale = hasDraft() && draftBaseSha !== state.sha;
  $("preview").disabled = !hasDraft() || stale;
  $("publish").disabled = !hasDraft() || !previewHash || !state.publishing;
  $("review-error").textContent = stale ? t("invalidDraft") : "";
  $("review-dialog").showModal();
}
$("preview").addEventListener("click", async () => {
  $("review-error").textContent = "";
  clearPreview();
  if (!validateProposalInputs()) return;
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
$("source").addEventListener("input", saveDraftDetails);
$("reason").addEventListener("input", saveDraftDetails);
$("publish").addEventListener("click", async () => {
  $("review-error").textContent = "";
  if (!validateProposalInputs()) return;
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
    generatedYamlDraft = "";
    generatedDraftSummary = "";
    generationSourceName = "";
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
  generatedYamlDraft = "";
  generatedDraftSummary = "";
  generationSourceName = "";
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
for (const name of ["workflows", "nodes", "playbooks", "mcp"])
  $("section-" + name).addEventListener("click", () => {
    section = name;
    selected = null;
    render();
  });
$("search").addEventListener("input", render);
$("add").addEventListener("click", () => {
  if (section === "nodes") openEdit("node", "create");
  else if (section === "playbooks") openEdit("node", "create", "", "", "playbook");
  else if (section === "mcp") openEdit("node", "create", "", "", "mcp_server");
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
      "GitHub App setup is not enabled for this Worker. Check its D1 binding and encryption secret.";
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
  loadGeneratorStatus();
});
for (const button of document.querySelectorAll("[data-close]"))
  button.addEventListener("click", () => {
    if (button.dataset.close === "edit-dialog" && pendingNodeRelation) pendingNodeRelation = null;
    $(button.dataset.close).close();
  });
translatePage();
load();
setupStatus();
loadGeneratorStatus();
fetch("/api/meta", { cache: "no-store" })
  .then((response) => response.json())
  .then((metadata) => {
    $("version").textContent = `TrikeDB v${metadata.version}`;
  })
  .catch(() => {
    $("version").textContent = "TrikeDB";
  });
