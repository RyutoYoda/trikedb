<p align="center">
  <a href="https://github.com/RyutoYoda/trikedb/blob/main/README.md">English</a>
  &nbsp;·&nbsp; <b>日本語</b>
  &nbsp;·&nbsp; <a href="https://github.com/RyutoYoda/trikedb/blob/main/README_zh.md">简体中文</a>
</p>

<p align="center">
  <img src="https://raw.githubusercontent.com/RyutoYoda/trikedb/main/docs/logo.png" width="260" alt="TrikeDB — ナレッジグラフをフリルに載せたトリケラトプス">
</p>

<p align="center">
  <a href="https://github.com/RyutoYoda/trikedb/actions/workflows/test.yml"><img src="https://github.com/RyutoYoda/trikedb/actions/workflows/test.yml/badge.svg" alt="tests" /></a>
  <a href="https://pypi.org/project/trikedb/"><img src="https://img.shields.io/pypi/v/trikedb?style=flat&color=4a6fa5&cacheSeconds=300" /></a>
  <img src="https://img.shields.io/pypi/pyversions/trikedb?style=flat&color=4a6fa5" />
  <img src="https://img.shields.io/badge/license-MIT-4a6fa5?style=flat" />
  <img src="https://img.shields.io/badge/SPARQL%201.1-3D7EBB?style=flat&logo=w3c&logoColor=white" />
  <img src="https://img.shields.io/badge/MCP-191919?style=flat&logo=modelcontextprotocol&logoColor=white" />
</p>

# trikedb

**エージェントが読めるナレッジグラフを、差分が読める1ファイルに。**

**まずはこちら:** [QuickstartをColabで試す](https://colab.research.google.com/github/RyutoYoda/trikedb/blob/main/examples/trikedb_quickstart_jp.ipynb) · [QuickstartをCLIで試す](https://github.com/RyutoYoda/trikedb/blob/main/docs/CLI_DEMO_jp.md) · [全パターン入りYAMLテンプレート](https://github.com/RyutoYoda/trikedb/blob/main/examples/trikedb_ontology_template.yaml) · [ライブグラフを見る](https://ryutoyoda.github.io/trikedb/) · [オントロジー編集UIをデプロイする](https://github.com/RyutoYoda/trikedb/blob/main/examples/review_app/README.md)

エージェントはコードなら読める。読めないのは、コードに書かれていないほうだ
——どのジョブがどのテーブルを作るのか、誰が持ち主なのか、よく似た2つの
サービスのどちらが生きているのか。だから推測する。そして出てくるのは、
それらしい名前の、存在しないものだ。

trikedb はそれを書き留めておく場所。YAML 1ファイルを、それが説明している
コードの隣、同じリポジトリに置く:

```yaml
ontology:
  predicates:
    PROVIDES: {description: ベンダーがデータ取込ジョブを提供する}
    INGESTS_TO: {description: ジョブがデータをテーブルに取り込む}
    MIGRATED_TO: {description: 旧データが移行先のテーブルに置き換わった}
  nodes:
    salesflow-crm: {type: service, label: Salesflow CRM}
    crm-sync-job: {type: job, label: CRM sync job, schedule: hourly}
    RAW_CRM_CONTACTS: {type: table, label: Raw CRM contacts}
    LEGACY_DUMP: {type: table, label: Legacy contacts dump, deprecated: true}
  triples:
    - {s: salesflow-crm, p: PROVIDES, o: crm-sync-job}
    - {s: crm-sync-job, p: INGESTS_TO, o: RAW_CRM_CONTACTS, schedule: hourly}
    - {s: LEGACY_DUMP, p: MIGRATED_TO, o: RAW_CRM_CONTACTS, deprecated: true}
```

このファイル**が**データベース。サーバーもデーモンもデプロイも要らない。
git で普通に差分が出て、人間が読めて、エージェントは本物の
[SPARQL 1.1](https://www.w3.org/TR/sparql11-query/) で問い合わせられる
——自前のサブセットではなく [Oxigraph](https://github.com/oxigraph/oxigraph)
が実行する——か、単にファイルを開いて読めばいい。

リレーショナルデータベースにある行も、R2RMLマッピングを使って
**仮想RDFグラフ**として参照できます。よく使うマッピングはTrikeDBのYAMLに定義し、標準R2RMLの
RDFモデルへ直接変換します。必要なときはTurtleとして出力できます。行は元のデータベースに置いたまま、読み取り専用の
DB-API接続からSPARQLで取得します。同じマッピングから、他のグラフシステム向けに
RDFスナップショットも出力できます。[仮想グラフの説明](https://github.com/RyutoYoda/trikedb/blob/main/docs/VIRTUAL_GRAPH.md)
では、対応範囲とテスト、データウェアハウス接続、性能上の制約、Neo4j連携を説明しています。
[標準仕様の対応状況](https://github.com/RyutoYoda/trikedb/blob/main/docs/STANDARDS_COMPATIBILITY.md)
では、対応済みと今後対応予定のW3C機能を区別しています。

まずはレベル1だけで十分です。リモートMCPや編集UIが必要になったら、次のレベルへ進めます。

| レベル | 名前 | できること |
|---|---|---|
| 1 | **Triceratops** | オントロジーYAMLをGitHubで管理し、Python、CLI、ローカルMCPサーバーから使う。 |
| 2 | **Brachio** | リモートMCPサーバーを動かし、ブラウザー上のAIエージェントからグラフを検索する。 |
| 3 | **T‑Rex** | オントロジー編集UIをデプロイする。YAMLの変更を確認してドラフトPRを作成できる。文書からのオントロジー生成はプレビュー機能。 |

<p align="center">
  <b>ライブデモ</b> —
  <a href="https://ryutoyoda.github.io/trikedb/">Dinosaur Egg社のグラフを見る</a>
</p>

<p align="center">
  <a href="https://ryutoyoda.github.io/trikedb/">
    <img src="https://raw.githubusercontent.com/RyutoYoda/trikedb/main/docs/trikedb-demo-light.png" width="1200" alt="Dinosaur Eggを選択し、周囲のグラフを薄く表示して詳細を開いたTrikeDBワークスペース。丸ノードと直線エッジ" />
  </a>
</p>

自分で同じグラフを作る場合は、[日本語CLI手順](https://github.com/RyutoYoda/trikedb/blob/main/docs/CLI_DEMO_jp.md)に `uv init` から質問、片付けまでを載せています。

## インストール

ワークスペース選択とYAML差分確認ができるデプロイ可能な編集画面は、架空データを使う
[オントロジーエディターの例](https://github.com/RyutoYoda/trikedb/blob/main/examples/review_app/README.md)を参照。

<p align="center">
  <a href="https://github.com/RyutoYoda/trikedb/blob/main/examples/review_app/README.md">
    <img src="https://raw.githubusercontent.com/RyutoYoda/trikedb/main/docs/edit_ontology.png" width="1000" alt="分岐するワークフローと工程間の矢印を表示した TrikeDB オントロジー編集画面" />
  </a>
</p>

```bash
pip install trikedb          # library + CLI
pip install 'trikedb[mcp]'   # + MCP server, so an agent can use it
pip install 'trikedb[all]'   # + serve, OAuth, SHACL, OWL, semantic search, S3 and virtual SQL graphs
```

オプション機能はすべて extra なので、コアは PyYAML + ruamel.yaml + rdflib + pyoxigraph のまま。
全一覧は[リファレンス](https://github.com/RyutoYoda/trikedb/blob/main/docs/REFERENCE_jp.md)にある。

## まず3つの事実から

スキーマもモデリング会議も要らない。事実を書いて、見る:

```python
from trikedb import TrikeDB

db = TrikeDB("graph.yaml")               # ファイルは最初の書き込みで作られる
db.add("salesflow-crm", "PROVIDES", "crm-sync-job")
db.add("crm-sync-job", "INGESTS_TO", "RAW_CRM_CONTACTS", schedule="hourly")
db.set_node("RAW_CRM_CONTACTS", type="table", pii=True)

db.query(["?vendor PROVIDES ?job", "?job INGESTS_TO ?table"])
db.to_html("graph.html")                 # ノード形状とエッジ線を切り替えられるグラフ画面
```

空のリポジトリからなら、Python を1行も書かずに:

```bash
pip install 'trikedb[mcp]'
trikedb init
```

空のリポジトリでは `trikedb init` が `graph.yaml` を作成する。必須のエージェント向け基本ルールは
MCPサーバーの指示として組み込まれており、ツールを呼ぶ前にクライアントへ渡される。
OntologyのノードやMarkdownファイルとしては保存されず、通常の編集画面から変更できない。
組織固有の追加ルールはグラフにグローバルプレイブックとして定義でき、基本ルールの後に渡される。
`init` はMCPクライアント設定を自動作成しない。プロジェクトディレクトリから
`trikedb connect codex` または `trikedb connect claude` を実行すると、インストール済みのクライアントCLIを使って登録する。
Codexはユーザー設定、Claude Codeはプロジェクトの `.mcp.json` に登録する。ChatGPTではリモートMCPまたはSecure MCP Tunnelと、別途接続登録が必要。

## YAML で順序付きワークフローを作る

ワークフローは、サービス・データ・文書と同じ知識グラフの一部です。推奨形式では、ワークフローと工程を `ontology.nodes` に一度ずつ定義し、`ontology.workflows` には順序だけを書きます。関連するサービスなどは通常の `ontology.triples` で結びます。

```yaml
ontology:
  predicates:
    HAS_STEP: {description: Workflow membership}
    NEXT_STEP: {description: Step order}
    USES: {description: A step uses a service or tool}
    READ_PLAYBOOK:
      description: Read this playbook before the workflow
      domain: workflow
      range: playbook
  nodes:
    customer-refresh:
      type: workflow
      label: Refresh customer data
      summary: Validate CRM records and publish them for analytics
      tags: [customer-data, daily]
    extract-records:
      type: process_step
      label: Extract from CRM
    validate-records:
      type: process_step
      label: Validate records
      agent:
        outputs: [validation-report]
    publish-records:
      type: process_step
      label: Publish for analytics
    request-review:
      type: process_step
      label: Request data review
    crm-system:
      type: service
      label: CRM
    validation-report:
      type: document
      label: Validation report
    review-playbook:
      type: playbook
      label: Customer data review guide
      path: playbooks/customer-review.md
  triples:
    - {s: extract-records, p: USES, o: crm-system}
    - {s: customer-refresh, p: READ_PLAYBOOK, o: review-playbook}
  workflows:
    customer-refresh:
      steps:
        - {id: extract-records, next: validate-records}
        - {id: validate-records, next: [publish-records, request-review]}
        - {id: request-review, next: publish-records}
        - {id: publish-records, next: end}
```

`type` はノードの種別、`label`・`summary`・`description`・`tags` は表示用の情報です。外部RDFで安定した識別子が必要なノードには `iri` を付けます。YAML内では短いIDで参照できます。

`workflows` のワークフローIDと工程IDは、`nodes` に `workflow` または `process_step` として定義済みである必要があります。最後の工程には `next: end` と書けます。厳格な読み込みでは、`agent.outputs` とトリプルの主語・述語・ノードをすべて宣言済みにします。標準述語は、読みやすい名前と正式な `iri` を述語定義に併記できます。

読み込み時に `workflows` は通常の `HAS_STEP`・`NEXT_STEP` トリプルへ変換されます。そのため、SPARQL、HTMLワークフローUI、`agent_workflow` の内部表現は変わりません。旧形式のインラインworkflowも互換性のため読み込めますが、新しい例とレビュー対象のグラフにはノードを明示する形式を使います。

## 実際に使うのはこの4つ

他にもあるが、役に立っているグラフはたいていこの4つで組み上がっている:

| | |
|---|---|
| `db.add(s, p, o, **attrs)` | 事実を書く。キーワード引数はすべてエッジ属性になる。揃えておく価値があるのは `prov=` で、どの事実もどこから来たか辿れるようになる |
| `db.act(s, p, o, by=…, state=…)` | **起きたこと**を記録する。時刻が打たれ、ノードの履歴に追記され、そのアクションが残した状態へノードが移る |
| `db.find(question, where=…)` | エージェントが欲しい検索。意味で広く拾ってから、プロパティの厳密一致で絞る |
| `db.sparql(query)` | パターンでは足りないときの、本物のクエリ言語 |

残り——推論、SHACL、ワークスペース、S3 やウェアハウス保存、HTTP サーバー——は
必要になったときそこにあり、それまでは何のコストにもならない。
[リファレンス](https://github.com/RyutoYoda/trikedb/blob/main/docs/REFERENCE_jp.md)参照。

## 標準RDFと受け渡す

編集とレビューにはYAMLを使い続ける。Turtle、N-Triples、JSON-LDを取り込み、
ほかのツールに標準RDFを書き出せる。任意のSHACL形状ファイルを指定すると、
保存前に取り込み後のグラフを検証する:

```bash
trikedb import graph.yaml external.ttl --shapes shapes.ttl --base https://example.org/kg/
trikedb turtle graph.yaml --base https://example.org/kg/ > graph.ttl
```

書き出し・クエリ・検証では同じ安定したbase IRIを使う。用語の対応と往復の限界は
[RDF受け渡しの仕様](https://github.com/RyutoYoda/trikedb/blob/main/docs/REFERENCE_jp.md#標準rdfとの受け渡し)を参照。
HTMLワークベンチは変わらない。

## それから、締める

読む価値のあるグラフは、ゴミが混ざらないグラフだけだ。何を言ってよいかを
宣言すれば、すべての書き込み経路——自分、CLI、エージェント——が同じ規則に従う。
形の検査はノードの型が分かっているところで、どちらの向きにも効く:

```python
db = TrikeDB("graph.yaml", ontology={
    "PROVIDES":   "SaaS vendor -> ingestion job",
    "INGESTS_TO": {"description": "ingestion job -> warehouse table",
                   "domain": "job", "range": "table"},
})

db.set_node("crm-sync-job", type="job")
db.set_node("RAW_CRM_CONTACTS", type="table")

db.add("crm-sync-job", "OWNS", "anything")                # OntologyError: 未宣言の述語
db.add("RAW_CRM_CONTACTS", "INGESTS_TO", "crm-sync-job")  # OntologyError: 向きが逆
```

アクションは**いつ実行してよいか**と**誰が署名できるか**も宣言できる——型検査
では届かないほうの半分だ。出荷される前に配達された注文は、どの型にも違反しない。
誰にも承認されていない価格変更は、型としては正しい。ここではどちらも拒否される:

```python
db.declare_link("DELIVERED_TO", domain="order", range="region",
                requires="SHIPPED_FROM",   # これが先に起きている必要がある
                by="courier")              # そしてこれが実行してよい者

db.act("ORD-25101", "DELIVERED_TO", "Riverside", by="Kai")   # OntologyError: 未出荷
```

## エージェントに渡す

グラフを MCP サーバーとして登録すると、エージェントは16個のツールを得る——
読み取りが `sparql` / `match` / `search` / `find` / `get_node` / `history` / `ontology` / `stats`、
書き込みが `add_triple` / `act` / `set_node` / `remove_triples` / `import_source`、
そして語彙を当て推量せずに文書を事実に変えるための
`extraction_prompt` / `preview_triples` / `add_triples`:

```json
{
  "mcpServers": {
    "kg": {
      "command": "uvx",
      "args": ["--from", "trikedb[mcp]", "trikedb", "mcp", "/absolute/path/to/graph.yaml"]
    }
  }
}
```

書き込みは YAML に自動保存されるので、エージェントの貢献はレビュー可能な git 差分
として届き、でっち上げようとした述語はオントロジーが弾く。これが「とりあえず
ドキュメントを全部投げ込む」への答えになる——**抽出するのはエージェント、
trikedb は検証された書き込み経路**。抽出は柔軟なまま、語彙は固い。

MCP クライアントが無い? なら統合はエージェントのプロジェクト指示の1行で済む
——*「パイプラインに触る作業の前に `graph.yaml` を読むこと」*——あとはファイルが働く。

## 文書を放り込む

trikedb はモデルを持たない。書くのはプロンプト、裁くのは答えで、あいだの一回を
誰が埋めるかは三通りある。プロンプトは**書き込み先のグラフそのものから**組まれる
——宣言済みの述語と、すでにある ノード名。だから答える側は `WORKS_AT` の横に
`EMPLOYED_BY` をでっち上げないし、ファイルにすでにいる会社にもう一つノードを
開いたりしない。

**一番用意するものが少ないのは、シェルで二つに分ける形だ。** 鍵も SDK も要らない。
あいだに立つのは人と、いつも開いているチャット窓でいい:

```bash
trikedb extract graph.yaml report.docx > prompt.txt # どこに貼ってもいい
trikedb import graph.yaml answer.md --dry-run       # 何が起きるか
trikedb import graph.yaml answer.md                 # 何が起きたか
```

**エージェントを使っているなら、貼る手間も要らない。**
[MCP サーバーとして登録すれば](#エージェントに渡す)、`extraction_prompt` →
`preview_triples` → `add_triples` の三つが同じ道をたどる。モデルはもう目の前に
いるので、用意するものは何もない。

**すでに従量課金のモデルがあって、スクリプトに組み込みたいなら**、あいだの一回を
自分で呼べばいい。`llm` はプロンプトを受け取ってテキストを返すだけの callable で、
使っている SDK を3行で包めば済む。5つの実例が
[examples/advanced/extract_providers.py](https://github.com/RyutoYoda/trikedb/blob/main/examples/advanced/extract_providers.py)
にある:

```python
from examples.advanced.extract_providers import anthropic

rows = db.extract(open("press-release.md").read(), llm=anthropic())
```

どの経路を通っても、最後の門は同じだ——`--dry-run`、`preview_triples`、
`db.preview` は同じ判定を返す。書かれる前に、一行ずつ:

```python
for f in db.preview(rows):          # まだ何も書かれていない
    print(f["verdict"], f["triple"], f["detail"])

# new       Acme BASED_IN Osaka
# new       Sato WORKS_AT Acme
# conflict  Tanaka WORKS_AT Globex
#           └ WORKS_AT is declared functional and Tanaka already holds 'Acme'
```

Word ファイルはそのまま入る: `.docx` の正体は XML を収めた zip なので、読むのに
依存は要らない。Google ドキュメントは Markdown で直接書き出せる
(ファイル → ダウンロード → Markdown)ので、そちらは元から読める。

`--dry-run` はそれ単体で価値があり、どのソースにも効く——CSV でも Markdown でも
別のグラフでも。各行が `new` / `same` / `update` / `rejected` / `conflict` のどれかと
その理由つきで返り、読み終わるまで何も書かれない。`conflict` は当て推量ではない:
`functional` と宣言された述語は主語ごとに目的語を一つしか持てないので、二つ目は
グラフが証明できる矛盾になる。

制約つきプロンプトは実際どれくらい効くのか? 回して確かめてほしい——題材も模範解答も
採点器も、比較用の無制約ベースラインも
[evals/](https://github.com/RyutoYoda/trikedb/tree/main/evals) にある。
スコアはコミットしていない。コミットされたスコアは、あるモデルのある日の数字に
しかならないからだ。

## 何を入れているか

- **エージェントにとっての、システムの記憶。** どのウェアハウスロールが何を読めるか、
  どの取り込みジョブが生きているか、変更はどのリポジトリでやるべきか。どれもコード
  には書いておらず、どれもエージェントが間違えるところだ。
- **サービスと持ち主の地図。** 誰が誰を呼ぶか、誰がオンコールか、似た名前の3つの
  サービスのどれが非推奨か。
- **前提条件つきの意思決定・障害ログ。** `act()` と `requires` があれば、承認されて
  いないものに「デプロイ済み」は記録できない——レビューのチェックリストではなく、
  書き込み時に強制される。
- **データガバナンス台帳。** PII を含むテーブル、アクセスしてよい者、保持期間。
  `by:` と `requires:` は、プルリクエストで差分が読める権限モデルそのものだ。

共通しているのは、誰かが意図して手入れした数百〜数千件という規模。グラフが成立し、
かつ信頼する価値がある大きさはそこにある。

## Markdown ファイルではだめなのか

Markdown は不正な書き込みを拒否できないし、そこへ書くエージェントも拒否できない
からだ。ここでは誰が書いても同じ検査を通る——述語が宣言されているか、向きが正しいか、
前提が満たされているか。そして構造化されていれば、grep では答えられない問いが出せる:
このテーブルから2ホップにあるもの全部、持ち主のいない PII カラム全部、3月から何が変わったか。

モデルの正答率にも測れる差が出る。[WebQSP](https://aclanthology.org/P16-2033/)
（ナレッジグラフQA）で、同じローカルモデルが**単体で 42.7%、trikedb のグラフを
文脈として与えると 77.7%**——300問の Hits@1、対応ありマクネマー検定 p = 9e-20、
1問あたり 0.59 秒。手法・注意点・スコアの感度分析は
[`benchmarks/`](https://github.com/RyutoYoda/trikedb/tree/main/benchmarks) に。

## trikedb ではないもの

- **抽出パイプラインではない。** 言語モデルを呼ばないし、鍵も預からないし、PDF も
  読まない。やるのは、あなたのオントロジーからプロンプトを書くことと、書き込みの前に
  全行をそれに照らして裁くこと。モデルも判断もあなたのものだ。抽出したグラフは
  ハルシネーションを受け継ぐ。こちらは、それが着地する前に見えるようにする側だ。
  trikedb 自身が動かすモデルは、任意の `[semantic]` 検索が使う小さな埋め込みモデル
  1つだけ — 初回に取得して、あとはローカルで動く。
- **数百万トリプル向けではない。** すべてメモリ上にあり、走査は線形。数百〜数千が、
  手入れされたグラフが成立する範囲。
- **自前の SPARQL エンジンではない。** 読み取りは Oxigraph、更新と OWL/SHACL は
  rdflib が実行する。後から本格的なトリプルストアへ移るのは書き直しではなく export。
- **Obsidian の代わりではない。** 人間のためのノートが欲しいならそちら。これは
  機械が間違えては困る事実のためのものだ。

## 次に読むもの

- [docs/REFERENCE_jp.md](https://github.com/RyutoYoda/trikedb/blob/main/docs/REFERENCE_jp.md) — 全機能、ファイル形式、互換性と安全性の契約 · [English](https://github.com/RyutoYoda/trikedb/blob/main/docs/REFERENCE.md) · [简体中文](https://github.com/RyutoYoda/trikedb/blob/main/docs/REFERENCE_zh.md)
- [docs/ARCHITECTURE_jp.md](https://github.com/RyutoYoda/trikedb/blob/main/docs/ARCHITECTURE_jp.md) — レイヤ構成と、新しいコードをどこに置くか
- [docs/SCALING.md](https://github.com/RyutoYoda/trikedb/blob/main/docs/SCALING.md) — 1k / 10k / 100k トリプルでの実測限界
- [examples/](https://github.com/RyutoYoda/trikedb/tree/main/examples) — まずは[ライブデモでもあるDinosaur EggのWorkspace](https://github.com/RyutoYoda/trikedb/tree/main/examples/workspace_split)を参照してください。入門は[英語版Quickstart](https://colab.research.google.com/github/RyutoYoda/trikedb/blob/main/examples/trikedb_quickstart.ipynb)または[日本語版Quickstart](https://colab.research.google.com/github/RyutoYoda/trikedb/blob/main/examples/trikedb_quickstart_jp.ipynb)をColabで試せます。全パターンは[網羅YAMLテンプレート](https://github.com/RyutoYoda/trikedb/blob/main/examples/trikedb_ontology_template.yaml)を参照してください。
- [evals/](https://github.com/RyutoYoda/trikedb/tree/main/evals) — 抽出の題材・採点器・比較用ベースライン
- [CONTRIBUTING.md](https://github.com/RyutoYoda/trikedb/blob/main/CONTRIBUTING.md) — テストの回し方と、良いプルリクエストの形

## ライセンス

MIT. Copyright (c) 2026 Ryuto Yoda.

### 同梱データ

同梱してある第三者データセットは1つ、してないものが1つある:

- **Freebase** — `examples/graphs/freebase/*.yaml` は Freebase ダンプからの小さな抜粋で、
  [CC BY 2.5](https://creativecommons.org/licenses/by/2.5/) ライセンス。任意の
  複数グラフデータセット例として同梱しており、ライブデモの実行には不要。
- **WebQSP** — ベンチマークの質問と正解は
  [The Value of Semantic Parse Labeling for KBQA](https://aclanthology.org/P16-2033/)
  (Yih et al., 2016) より、`rmanluo/RoG-webqsp` の再配布版を経由して使っている。
  データセットの中身はここには置いていない。`benchmarks/webqsp_bench.py prepare` が
  実行時にテストスプリットをダウンロードする。リポジトリにあるのは
  `benchmarks/*_data.json` — 上の数字とグラフが読んでいる採点結果のほうだ。

どちらも trikedb を使うのに必要ではない。
