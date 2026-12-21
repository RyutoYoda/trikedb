<b>日本語</b> · [English](ARCHITECTURE.md) · [日本語](ARCHITECTURE_jp.md) · [简体中文](ARCHITECTURE_zh.md)

# アーキテクチャ

1つの編集可能なグラフは1つのYAMLまたはJSON文書です。ストレージはバイト列とversion token、コアは事実とメタデータ、アダプターはPython・CLI・MCP・HTTPを担当します。R2RMLの仮想グラフは別の読み取り経路で、既存のリレーショナル行をRDFとして参照し、YAML文書へコピーしません。小さな組み込みグラフライブラリで、トランザクション付きRDF datasetサーバーではありません。

```mermaid
flowchart TB
    LA["<b>層1</b><br/>インターフェース — 書き込み"]
    LG[" "]
    LB["<b>層2</b><br/>コア — ちょうど1つ"]
    LC["<b>層3</b><br/>ストレージ — 1つを選ぶ"]
    LD["<b>層4</b><br/>投影 — 保存しない"]
    LE["<b>層1</b><br/>インターフェース — 読み取り"]
    LA ~~~ LG ~~~ LB ~~~ LC ~~~ LD ~~~ LE

    WA("エージェント<br/>MCP")
    WC("アプリ<br/>REST · Python")
    WI("一括import<br/>CSV · Markdown · YAML<br/>Turtle · N-Triples · JSON-LD<br/>任意のSHACL検証後に保存")
    WP("プログラム<br/>SPARQL UPDATE")
    G{{"宣言・書き込みガード<br/>語彙 · domain → range · requires · by<br/>型変更は既存edgeを再検査 · batchは原子的に確定"}}
    C("<b>1つの文書</b><br/>triples · nodes · 述語宣言 · workflow · R2RML mappings")
    subgraph pick["グラフはこのうち1つに存在 — 2つには存在しない"]
        direction LR
        SF("ファイル<br/>graph.yaml · graph.json")
        SO("オブジェクト<br/>s3:// · gs:// · az://")
    end
    RT("既存のSQLテーブル<br/>SQLite · Snowflake · BigQuery · Databricks")
    RM("R2RMLマッピング<br/>TrikeDB YAMLまたはTurtle · 読み取り専用DB-API")
    RV("仮想RDFグラフ<br/>SPARQL · RDF出力")
    PO("oxigraph<br/>SPARQL SELECT · ASK")
    PR("rdflib.Graph<br/>更新 · owlrl · pyshacl<br/>Turtle · JSON-LD出力")
    PN("networkx<br/>グラフアルゴリズム")
    PD("エンジンなし<br/>ページ内の文書")
    subgraph query["<b>クエリ・検索</b> — 導出されるview・保存しない"]
        direction TB
        QAPI["ユーザーAPI<br/>sparql · query/match · find · search"]
        QENG["内部エンジン<br/>Oxigraph: SPARQL SELECT / ASK<br/>rdflib: 更新 · CONSTRUCT · OWL / SHACL<br/>遅延embedding: クエリ時 · 文単位cache"]
        QAPI --> QENG
    end
    RQ("agent MCP · CLI · REST · Python · HTML<br/>グラフを読むすべての入口")
    RG("プログラム<br/>Python")

    WA --> G
    WC --> G
    WI --> G
    WP --> G
    G --> C
    C <--> SF
    C <--> SO
    SF ~~~ PO
    SF ~~~ PR
    SO ~~~ PN
    C -.-> PO
    C -.-> PR
    C -.-> PN
    C -.-> PD
    C -.-> QAPI
    C -.-> RM
    RT --> RM --> RV --> RG
    QENG --> RQ
    PO --> RQ
    PR --> RQ
    PN --> RG
    PD --> RQ

    style pick fill:none,stroke:#9aa4b3,stroke-width:1px,stroke-dasharray:4 6,color:#8d97a6
    style query fill:#f5f0ff,stroke:#8055e6,stroke-width:2px,color:#3a2568
    classDef lbl fill:none,stroke:none,color:#4b5563
    classDef iface fill:#eef1f6,stroke:#8d9aad,color:#1f2937,rx:10,ry:10
    classDef core fill:#fbf1d8,stroke:#b07d17,color:#5a4409,rx:10,ry:10
    classDef store fill:#e3f3f4,stroke:#2b8a9c,color:#0c454f,rx:10,ry:10
    classDef proj fill:#efe9fb,stroke:#8055e6,color:#3a2568,rx:10,ry:10
    class LA,LG,LB,LC,LD,LE lbl
    class WA,WC,WI,WP,RQ,RG iface
    class C,G core
    class SF,SO,RT store
    class PO,PR,PN,PD,QAPI,QENG,RM,RV proj
```

図は上から下へ読みます。コアは1つの文書、ストレージは選んだ保存先1つ、
投影は追加コピーではなく導出されたviewです。実際に文書を運ぶ矢印は実線、
必要なときだけ作るものは点線です。ガードは対応するAPI書き込みを守りますが、
手編集ファイルは既定では修復のため開けますが、`audit`と任意の厳格loadでエラーを拒否できます。

R2RML経路は通常の文書ストレージから独立しています。YAMLの`ontology.mappings`は
`r2rml_mapping`ノードIDをキーにした設定で、ノード属性や通常のトリプルには投影されません。
仮想グラフを開くときに標準R2RML RDFへメモリ上でコンパイルし、呼び出し側から渡された
DB-API接続を使って元テーブルを読みます。Turtleマッピングも引き続き利用できます。
一般的なSPARQL-to-SQL最適化や、既存MCP・HTMLアダプターからの仮想行読み取りは提供しません。
詳細は[仮想グラフのマッピング仕様](VIRTUAL_GRAPH.md)を参照してください。

独自のYAMLによるワークフロー記法は、トリプルとノード属性として同じ1つの文書に残ります。
R2RMLマッピングも`ontology.mappings`として同じ文書に置けますが、通常のRDF投影とは別の設定です。
RDFファイルは交換形式であり、別の保存層ではありません。取り込み時にSHACL shapesを指定した場合は、
変更をメモリ上で検証し、成功した場合だけ保存します。

## エージェントワークフローと共通Markdown

workflow定義とMarkdownガイドはレビュー可能なファイルとして管理します。
`scope: global` のPlaybookはworkflow選択前に配布し、workflowに接続したPlaybookは
`start` 後に配布します。Workflow APIは同じ呼出者のタスクコンテキストで選択と開始を結び、
実行記録には本文でなく内容ハッシュを保存します。配布は記録できますが、エージェントが
本文を読んだことや従ったことまでは証明しません。

```mermaid
flowchart LR
    Y["グラフYAML<br/>global Playbook + workflowトリプル"]
    M["Markdownファイル<br/>global / workflow Playbook"]
    B["任意のWorker bundle<br/>グラフ + 参照Markdownを同梱"]
    T["実行環境<br/>標準MCP または Cloudflare Worker"]
    P["prepare_task(query)<br/>共通Markdownを配布"]
    A["エージェント<br/>workflowを明示選択"]
    R["recommend / select / list<br/>同じtask_id"]
    S["start(workflow_id, task_id)<br/>候補と定義を検証"]
    L["実行記録<br/>SQLite または Worker D1<br/>ID・ハッシュ・状態。依頼文/本文なし"]
    X["execute_step<br/>信頼済みhost executorがある場合のみ"]
    Y --> T
    M --> T
    Y --> B --> T
    M --> B
    T --> P --> A --> R --> S --> L
    S --> X
    R -. "候補を選択" .-> A
```

Workerはglobal Playbook、workflowに接続したPlaybook、workflowから参照したローカルskillだけをbundleし、
D1にタスクコンテキストと実行状態を保存します。
リモートskillの取得や外部MCPツールの実行はしません。[Workerの構成](../mcp/cloudflare-worker/README.md)。

## データと投影

`Triple`はs/p/o・edge属性・任意の`rdf_terms`を保存します。既存文書は従来どおり、名前を`urn:trikedb:`配下のIRIにし（http/https/urnは絶対値）、空白入りobjectはliteralにします。明示RDF termはIRI・blank node・literalのdatatype/languageを保持します。空白入りエンティティ名にはobjectを明示IRIにしてください。

`_statements()`がRDF投影を定義し、rdflib・Oxigraphが利用し、Turtle・JSON-LDは同じ投影を出力します。node属性はliteralになり、文字列の`type`は標準のクラス指定に使える`rdf:type`にもなります。edge属性は生成blank nodeのstatementに付きます。合成メタデータはUPDATE WHEREで読めますが、SPARQLでは削除できません。NetworkXは文書から文字列表現のproperty graphを作りますが、無損失のRDF datasetではありません。

## 更新と失敗

ontologyが空でない場合、add・import・SPARQL INSERTは述語を検査します。HTTP(S)の絶対述語はRDF/OWL語彙用の例外です。通常のloadは修復を許し、auditは未宣言述語をエラーとして報告します。厳格loadはauditエラーを拒否します。reloadは保存文書からontologyを再構築します。

APIが返すTriple・属性は独立したコピーです。変更はAPIを通してキャッシュを無効化してください。nodes_meta・ontology・内部フィールドの直接変更はキャッシュ整合性のある更新として未対応です。batchは本体や最終saveの失敗時に事実・属性・ontologyを戻し、入れ子にも対応します。分散トランザクションではなく、内部で明示saveした内容や外部副作用は取り消せません。

## 永続化と競合

ローカルsaveはユーザーのcache内のファイル別lock下で内容ハッシュを比較し、同じディレクトリの一時ファイルをwrite/fsync後にreplaceします。既存権限とsymlink先を保ち、新規ファイルは0600です。replace前の失敗では旧内容を保持します。同一ホスト・ユーザーのTrikeDBプロセスは協調しますが、lockを無視する外部プログラムとの同時書き込みには競合が残ります。ディレクトリfsyncを含む停電耐性は保証しません。

S3は条件付き単一PUT（ETag/If-Matchまたは存在しない場合の作成）を使います。成功したwrite自身のcommit tokenを返し、保存後HEADで別writerのtokenを採用しません。S3の条件付きmultipartは未対応。他のfsspec backendにはCAS保証がありません。

1つのserve内のREST/MCPは同じTrikeDBを共有し、再入可能lockで操作を直列化します。ローカルファイルは各リクエスト前に内容ハッシュを確認し、外部編集を読み直します。MCPは条件付き保存の競合時にreloadして操作を再適用します。別プロセスはメモリを共有しません。Python呼出側は自分で同期し、競合後にreloadしてください。read_onlyは公開APIを保護し、任意のPythonメモリ操作までは制限しません。

## モジュールと層

`model` は「事実とは何か」。`rules` / `rdf` / `reasoning` が文書の意味を、`storage` / `persistence` が入出力を、`audit` が出来上がった文書の読み取りを、`merge` が「これから入ってくる一括分がこの文書に何をするか」を担当します。`db` はそれらを束ねたストア — メソッドは各モジュールへの委譲で、モジュール側はストアを第一引数で受け取り、`db` を import し返しません。`html` / `importers` / `extract` / `embeddings` はコアの**上**に置いています: グラフが、それを描くページや、そこから組み立てられるファイル形式や、抽出器や、入っているとは限らない埋め込みモデルに依存してはいけないからです。`prompts` は `templates` と並んで最下層です — プロンプトはデータなので、抽出精度の変更が人の読める差分として届きます。`cli` / `mcp_server` / `serve` がその上の入口です。

import は上の層から厳密に下の層へ、一方向だけ。関数内 import は任意アダプタを任意のままにする手段なので依存には数えません（`db.to_html()` は呼ばれたときに `html` を、`db.extract()` は `extract` を import します）。`extract.py` については、標準ライブラリと trikedb 自身以外を import したら落ちる回帰テストも置いています: モデルプロバイダを同梱しないことこそが機能であり、何も検査していない保証は、誰かが import を足すまでの保証だからです。`tests/test_architecture.py` が層を宣言し、コードが合わなくなればビルドが落ちます — 層を決めずに新しいモジュールを足した場合も含めて。**宣言し、それを強制する**、このライブラリがオントロジーについて主張しているのと同じことを、リポジトリ自身にも適用しています。

## クエリと対応範囲

SELECT/ASKは通常Oxigraph、CONSTRUCT/DESCRIBE・fallback・更新・OWL/SHACLはrdflibです。pattern queryは独自のマッチングです。SPARQLの曖昧な先頭はパーサーで判定し、PREFIXやコメントにも対応します。

`search()`は意味検索の投影です。現在のtripleとnode属性を文にし、クエリされたときだけembeddingを遅延生成し、グラフ文書の外に文単位の交換可能なcacheとして保持します。`find()`は広い意味検索のrecallと厳密な構造filterを組み合わせます。どちらも保存された事実を変更しません。

更新は単一default graphのINSERT/DELETEとCLEAR/DROP DEFAULTに対応します。named graph更新、WITH/USING、LOAD/CREATE/COPY/MOVE/ADDは保存前に拒否します。合成メタデータの削除には属性APIを使ってください。SPARQLの戻り値は文字列で、型付きresults protocolではありません。型付きRDFはto_rdflib/to_jsonldで取得できます。

API更新後はクエリキャッシュを再構築します。意味検索は文ごとにembeddingをキャッシュし、変更分を再計算します。保存は文書全体を書き直します。過去の速度図は記録当時の版・環境の観測で、現行版の速度保証ではありません。

## HTMLと検証

配布物はHTML1個です。通常はvis-networkとOxigraph WASMをCDNから取得しますが、`offline=True` では固定バージョンのJS/WASMとライセンス表示を埋め込み、ネット接続なしで `file://` から使えます。グラフはscript-safe JSONと文脈別DOMエスケープで出力します。描画内部は数値ID、表示は元の名前を使い、特殊名との衝突を避けます。非有限数は文字列として表示します。

tests/test_review_regressions.pyは監査での不具合とRDF・保存境界、tests/browser_smoke.pyは通常・悪意ある入力を新規ブラウザで検証します。公開前の検証はsdistと依存下限も対象にします。fake storageテストはプロトコルの検証で、実クラウド耐久性の証明ではありません。[API](REFERENCE_jp.md)と[測定条件](../benchmarks/README_jp.md)も参照してください。

### 書き込みガードが通すもの・弾くもの

ガードは自然文をLLMが読んで「もっともらしいか」を推測するものではなく、宣言に
基づく書き込み検証です。ここでいう述語は、`SHIPPED_FROM`（どこから出荷したか）や
`DELIVERED_TO`（どこへ配送したか）のような「関係の名前」です。宣言は説明だけ
（許可する関係の一覧）にも、`domain`・`range`・`requires`・`by`を持つルール
（プログラムが書き込み時に自動チェックする決まり）にもできます。事実と宣言は
同じ文書とdiffに入ります。

この判定に使っている技術は、自然言語AIやベクトル検索ではありません。TrikeDBの
Pythonコードにある決定的なルール検証器が、毎回同じ入力に同じ結果を返します。

- 関係名は宣言一覧との文字列照合で確認します。
- `domain`・`range`は、ノードに記録された種類とedgeの両端を照合します。
- `requires`は、述語と端点の索引（検索用のハッシュ表）から過去の事実を探し、
  時刻を比較します。複数段の条件は、固定長の`(主語・関係・目的語)`パターンを
  変数で結ぶ、決定的なグラフ照合です。
- `by`は担当者の有無と、分かっている担当者の種類を確認します。
- `batch()`は処理途中の状態を保存し、最後に条件を再確認します。失敗したら、
  事実・ノード情報・宣言を元の状態へ戻します。

つまり「論理的におかしい」をAIが意味で判断しているのではなく、宣言を小さな
プログラム上の条件に変換し、書き込みの直前に照合しています。`rdflib`と
`Oxigraph`は主にRDF/SPARQLのクエリ実行エンジンであり、この基本的な書き込み
ガードそのものではありません。OWL推論やSHACL検証も別の読み取り・検証機能で、
書き込みガードの代わりに曖昧な判断をするものではありません。

```yaml
ontology:
  predicates:
    SHIPPED_FROM: {domain: 注文, range: 倉庫}
    DELIVERED_TO:
      domain: 注文
      range: 地域
      requires: SHIPPED_FROM
      by: courier
  nodes: {}
  triples: []
```

```python
db.add("ORD-1", "SHIPPED_FROM", "WH-1")       # 注文から倉庫への関係なので通る
db.add("ORD-1", "DELIVERED_TO", "Tokyo",       # 担当者が指定されていないので弾く
       at="2026-09-14")
db.act("ORD-1", "DELIVERED_TO", "Tokyo",        # 先に出荷済みなら通る
       by="Courier-7", at="2026-09-14")
db.add("ORD-1", "DELIVER_TO", "Tokyo")          # 関係名の書き間違いなので弾く
```

`注文-1`や`東京`のようなノード名・値は、日本語でも自由に付けられます。
`SHIPPED_FROM`や`DELIVERED_TO`は、上の宣言と照合する関係名そのものなので、
この例では実際のコードで使われる名前を残しています。つまり、上の例は説明の
ために英語の識別子を使っていますが、実際には次のようにも書けます。

```text
db.add("注文-1", "SHIPPED_FROM", "倉庫-1")
db.act("注文-1", "DELIVERED_TO", "東京", by="配送担当-7", at="2026-09-14")
```

未宣言の関係名は保存前に拒否します。端点（関係の両端）の種類が分かっていれば、
逆向き・不適合なedgeも拒否します。`by`は「誰が担当したか」を必須にし、担当者の
種類も検査します。`requires`は「先に何が起きていなければならないか」という前提で、
時刻と、actionのどちらかの端点に必要な過去の事実を要求します。
たとえば「その注文が先に出荷され、同じ商品を含んでいること」のような複数段の前提も、
関係をたどって厳密に照合します。形式が壊れた`requires`は、実行時ではなく宣言時に
弾きます。

ファイル取り込み（import）も同じ`add()`経路を通ります。`batch()`や一括import中に
後から証拠が届き得る前提は保留し、処理の最後に再検査します。それでも失敗すれば
取り込み全体をrollback（なかったことに戻す）します。`set_node()`で後から種類を
付けた場合も既存edgeを再検査します。まだ種類が不明なら推測で拒否せず、`audit()`が
未解決として報告します。

境界も意図的です。APIの`add`・`act`、ファイル取り込み、対応するSPARQL insertは
該当する検証を強制します。通常のloadは手編集YAMLを修復できるようにしますが、
`audit()`は未宣言の関係名をエラーとして報告し、`validate_on_load=True`はopenと
reloadでauditの全エラーを拒否します。SHACL検証とは別です。

### ガードが実際に行っていること

重要な処理は、特別なAIではなく普通のPythonコードです。対応するAPIからの
書き込みは、次の順番で検査されます。

```python
self._check_predicate(p)          # 関係名が宣言されているか
self._check_link(s, p, o)         # 両端の種類と向きが合っているか
self._check_action(triple)        # 時刻・前提条件・担当者が正しいか
```

最初は、関係名が宣言一覧にあるかを調べます。次に、宣言された`domain`（関係の
始点に許される種類）と`range`（終点に許される種類）を、両端のノードの種類と
照合します。最後に`by`、`requires`、時刻を確認します。検査に失敗すると
`OntologyError`というエラーになり、新しい事実を保存する前に止まります。

前提条件の確認にLLMは使いません。TrikeDBは「関係名＋端点」を使った検索用の
索引を持ち、必要な過去の事実を探して時刻を比較します。前提が複数段なら、
`(主語・関係・目的語)`の固定長パターンをつないで照合します。batchの途中で、
後から届く入力によって結果が変わり得るものは一度保留し、最後にもう一度確認します。
それでも失敗したら、batch全体を元の状態に戻します。

`rdflib`と`Oxigraph`が裏でこの判定をしているわけではありません。これらは
RDF/SPARQLのクエリや投影を実行するエンジンで、書き込みガード本体は`rules.py`です。
