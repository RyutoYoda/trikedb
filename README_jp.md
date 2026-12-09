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

エージェントはコードなら読める。読めないのは、コードに書かれていないほうだ
——どのジョブがどのテーブルを作るのか、誰が持ち主なのか、よく似た2つの
サービスのどちらが生きているのか。だから推測する。そして出てくるのは、
それらしい名前の、存在しないものだ。

trikedb はそれを書き留めておく場所。YAML 1ファイルを、それが説明している
コードの隣、同じリポジトリに置く:

```yaml
ontology:
  predicates: {}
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

<p align="center">
  <a href="https://ryutoyoda.github.io/trikedb/workspace.html">
    <img src="https://raw.githubusercontent.com/RyutoYoda/trikedb/main/docs/trikedb-sample.png" alt="ライトテーマの TrikeDB グラフ画面 — Freebase の事実とノード詳細パネルを表示" />
  </a>
</p>

<p align="center">
  <b>ライブデモ</b> —
  <a href="https://ryutoyoda.github.io/trikedb/">会社を5つのグラフで表したもの</a>
  &nbsp;·&nbsp; <a href="https://ryutoyoda.github.io/trikedb/pipeline.html">アクションログ付きのデータ基盤</a>
  &nbsp;·&nbsp; <a href="https://ryutoyoda.github.io/trikedb/workspace.html">実データ600件・フィルタ可能・ブラウザ内 SPARQL コンソール付き</a>
</p>

## インストール

YAML差分を確認できるローカルの編集画面は、架空データだけを使う
[Docker版オントロジーエディターの例](https://github.com/RyutoYoda/trikedb/blob/main/examples/review_app/README.md)を参照。
GitHub AppによるドラフトPR作成は任意で設定できる。

<p align="center">
  <a href="https://github.com/RyutoYoda/trikedb/blob/main/examples/review_app/README.md">
    <img src="https://raw.githubusercontent.com/RyutoYoda/trikedb/main/docs/edit_ontology.png" width="1000" alt="架空データの分岐するワークフローと工程間の矢印を表示した TrikeDB オントロジー編集画面" />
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
db.to_html("graph.html")                 # チームに渡せるクリック可能なページ
```

空のリポジトリからなら、Python を1行も書かずに:

```bash
trikedb init graph.yaml --template agent-memory   # 形のある初期グラフを書き出す
trikedb add graph.yaml salesflow-crm PROVIDES crm-sync-job
trikedb query graph.yaml -w "?vendor PROVIDES ?job"
trikedb ui graph.yaml                             # ブラウザで開く
trikedb fmt graph.yaml                            # 長いインラインYAMLをレビューしやすく整形
```

## YAML で順序付きワークフローを作る

`ontology.workflows:` は業務やデータ処理の流れを書くための簡潔な形式だ。
**別のワークフロー専用データベースではなく、通常のナレッジグラフを記述する
入力形式**である。読み込むと RDF のノードとトリプルに変換され、保存・差分確認・
PyOxigraph による SPARQL 検索をそのまま行える。

```yaml
ontology:
  predicates: {}
  workflows:
    customer-refresh:
      label: 顧客データ更新
      summary: CRMのレコードを検証し、分析用データを公開する
      tags: [domain:customer-data, cadence:daily]
      workflow_facets:
        - label: データソース
          values: [CRM]
        - label: 変換ツール
          values: [dbt]
      steps:
        - id: extract-records
          label: CRMから取得
          next: [validate-records]
        - id: validate-records
          label: レコードを検証
          next: [publish-records, request-review]
        - id: publish-records
          label: 分析用データを公開
        - id: request-review
          label: データをレビュー
          next: [publish-records]
```

ワークフローと各工程に変わらない `id` を付ける。工程の `next` には直後の工程を
指定する。複数の接続先で分岐を、複数の接続元で合流を表せる。この例では取得、
検証の後にレビューまたは公開へ進み、レビュー後は公開へ合流する。ラベル、YAMLの
記載順、タグから工程の順番が推測されることはない。
最後の工程は `next: end` と書く。これは終了を表す読みやすい目印で、RDFには
次工程への関係を作らない。`next` 自体を省略しても同じ意味だが、例では終了を明示する。

読み込み時、TrikeDB は `workflow` ノードと各 `process_step` ノードを作る。
各工程への所属と順番は `HAS_STEP`、`next` の接続は方向付き `NEXT_STEP` になる。
つまり、生成されるのは通常の RDF トリプルであり、他の知識と一緒に検索できる。
保存しても、記述した `ontology.workflows:` とコメントを維持する。工程や接続の編集は
元の定義へ書き戻す。長いインライン記法は `trikedb fmt` で明示的に整形できる。
既存のノード・トリプル形式の工程を読みやすい定義へ移す場合は
`trikedb fmt graph.yaml --workflows` を使う。RDFの内容は変えず、Gitで差分を確認する。

構造も読み込み時に検証される。IDの重複、ワークフロー内にない `next` の参照先、
循環、分断された工程グラフは拒否される。明示した `order` は各 `NEXT_STEP` の
向きに沿って増加しなければならない。省略時はYAMLの工程順から番号が付く。分岐と
合流は許可される。分岐の業務上の条件は `description` や `properties` に書く。
順序グラフが表すのは工程の前後関係であり、条件の意味までは推測しない。
`next_mode: choose_one` を明示すると、エージェントが接続先を一つ選び、理由を記録できる。
指定しない分岐は従来どおり並列の必須工程として扱う。

### エージェントに工程を案内する

`trikedb[mcp]` で公開すると、`agent_workflow` ツールからワークフローの検索・一覧、
実行開始、実行可能な次工程、理由付きの分岐選択と任意工程のスキップ、完了記録、再開を扱える。Snowflake・dbt・Tableau
などの外部ツールを自動実行する機能ではない。各工程の `agent:` に使用ツール、
開始条件、成果物、テスト・E2E の完了条件を宣言できる。完了時には宣言した
成果物と合格した検証の参照先が必要になる。JUnitレポートやGitHub Actionsの実行結果を
照合するゲートも宣言できる。認証情報はYAMLに記載しない。[架空のサンプル](examples/agent_workflow_decision.yaml)
と[ツール仕様](docs/REFERENCE.md#agent-workflow-mcp)を参照。
ワークフロー選択より前に全タスクへ渡す共通ガイドは、`type: playbook` ノードに `scope: global` とグラフ内のMarkdownパスを設定します。任意のpriority（0〜100）は配布順に使います。共通ガイドを宣言した場合、MCPサーバーは `prepare_task` → `recommend` / `select` / `list` → `start` をゲートし、選択を同じ短時間有効なタスクコンテキストに結び付けます。実行記録に本文は残さず、配布ハッシュを記録します。配布記録はモデルが本文を読んだ・従った証明ではなく、MCPだけで全てのホスト依頼をTrikeDBへ通すことも強制できません。強制したい条件はworkflow gateに置いてください。[架空のサンプル](https://github.com/RyutoYoda/trikedb/blob/main/examples/agent_global_playbook.yaml)と[アーキテクチャ図](https://github.com/RyutoYoda/trikedb/blob/main/docs/ARCHITECTURE_jp.md)を参照。

### ワークフローを表示する

標準の `HAS_STEP` と `NEXT_STEP` を使うと、HTML ワークベンチでワークフロー選択が
自動で有効になる。

```python
from trikedb import TrikeDB

db = TrikeDB("graph.yaml")
db.to_html("graph.html")
```

ネット接続なしで `file://` から開く配布用HTMLは
`db.to_html("graph.html", offline=True)` または
`trike ui generate graph.yaml --offline -o graph.html` で作る。
固定バージョンのvis-networkとOxigraph JS/WASMを埋め込むため、ファイルは大きくなる。

コマンドラインなら `trikedb ui graph.yaml` で生成できる。選択パネルでは名前を
検索し、`tags` の値で絞り込める。ワークフローを選ぶと工程が順序付きで表示され、
**← 全体に戻る**でグラフ全体へ戻る。独自の述語を使う場合は、`to_html()` の
`workflow_predicates` / `workflow_membership_predicate` または対応するCLIオプションを指定する。

HTMLワークベンチの左側には検索・絞り込み・SPARQLをまとめ、上部には同梱の
TrikeDBロゴと `--title` で変更できるグラフ名を表示する。SPARQLの `SELECT` 結果は
左側の表示範囲で指定した段数までグラフに表示できる。0なら結果のノードだけになる。

### 工程順とツール・データの関係を分ける

`NEXT_STEP` に入れるのは処理工程だけだ。ツール、プラットフォーム、dbtモデル、
個別のデータオブジェクトは独立したグラフノードにし、関係する工程と
`IMPLEMENTED_BY` / `USES` / `RUNS_ON` / `READS_FROM` / `WRITES_TO` などで結ぶ。
ワークベンチはこれらを工程とは別のレーンに表示する。ツールやデータが工程順の
一部になることはない。対象モデルやオブジェクトが分かるなら、具体的なノードを記録する。

`tags` は領域や頻度など、ワークフローの分類と絞り込みに使う。`workflow_facets` は
データソースやツール区分など、選択カードに表示する説明情報だ。実際に使うシステムや
データを特定するグラフノード・関係の代わりにはならない。対応フィールド、RDF形式、
独自述語の指定は[リファレンス](https://github.com/RyutoYoda/trikedb/blob/main/docs/REFERENCE_jp.md)を参照。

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
[examples/extract_providers.py](https://github.com/RyutoYoda/trikedb/blob/main/examples/extract_providers.py)
にある:

```python
from extract_providers import anthropic      # examples/extract_providers.py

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
- [examples/](https://github.com/RyutoYoda/trikedb/tree/main/examples) — デモの裏にあるグラフと、[実行できるノートブック](https://github.com/RyutoYoda/trikedb/blob/main/examples/trikedb_quickstart.ipynb)
- [evals/](https://github.com/RyutoYoda/trikedb/tree/main/evals) — 抽出の題材・採点器・比較用ベースライン
- [CONTRIBUTING.md](https://github.com/RyutoYoda/trikedb/blob/main/CONTRIBUTING.md) — テストの回し方と、良いプルリクエストの形

## ライセンス

MIT. Copyright (c) 2026 Ryuto Yoda.

### 同梱データ

同梱してある第三者データセットは1つ、してないものが1つある:

- **Freebase** — `examples/graphs/freebase/*.yaml` は Freebase ダンプからの小さな抜粋で、
  [CC BY 2.5](https://creativecommons.org/licenses/by/2.5/) ライセンス。デモページを
  元データから作り直せるように、リポジトリに入れてある。
- **WebQSP** — ベンチマークの質問と正解は
  [The Value of Semantic Parse Labeling for KBQA](https://aclanthology.org/P16-2033/)
  (Yih et al., 2016) より、`rmanluo/RoG-webqsp` の再配布版を経由して使っている。
  データセットの中身はここには置いていない。`benchmarks/webqsp_bench.py prepare` が
  実行時にテストスプリットをダウンロードする。リポジトリにあるのは
  `benchmarks/*_data.json` — 上の数字とグラフが読んでいる採点結果のほうだ。

どちらも trikedb を使うのに必要ではない。
