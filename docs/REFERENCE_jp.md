<b>日本語</b> · [English](REFERENCE.md) · [日本語](REFERENCE_jp.md) · [简体中文](REFERENCE_zh.md)

# trikedb リファレンス(日本語版)

全機能と使い方。
設計思想は [ARCHITECTURE_jp.md](ARCHITECTURE_jp.md)、ベンチマークは
[benchmarks/](../benchmarks/) を参照。


**互換性と保証範囲。** 単一default graphのSPARQL読取とINSERT/DELETE・CLEAR/DROPに対応し、named graph/dataset更新は拒否します。従来形式の空白入りobjectはliteralです。`New York`のようなエンティティには `rdf_terms={"o": {"kind": "iri"}}` を指定してください。SPARQLで挿入したRDF型・言語タグ・blank nodeは保存後も保持します。RDF/JSON-LDはメタデータを含むRDF投影を保持し、pattern/NetworkX/SQLは文字列の名前を使います。

返り値のTriple・属性はコピーです。変更は専用APIで行ってください。batchは本体や最終save失敗時にメモリを戻しますが、中の明示save・外部副作用は取り消せません。reloadは保存されたontologyを採用します。設定された述語ホワイトリストはAPI挿入時に検査し、HTTP(S)述語は例外です。手編集ファイルは修復のため既定では開けますが、auditは未宣言の述語をエラーとして報告し、`validate_on_load=True`はopenとreloadでauditのエラーを拒否します。SHACLは別の検証です。

ローカル保存はファイルごとのlock下で内容ハッシュを比較してからatomic replaceし、古い状態からの保存は`ConcurrentWriteError`で拒否します。MCP/RESTはリクエスト前にローカルファイルの外部変更を読み直します。Pythonからは競合後に`reload()`します。S3/SQL条件付き保存は自分のcommit tokenを保持し、他のfsspec backendには同じ保証がありません。HTML表示は既定ではvis-network/OxigraphのCDNを使い、`offline=True`では固定版のアセットを埋め込みます。[APIの詳細](https://github.com/RyutoYoda/trikedb/blob/main/docs/REFERENCE_jp.md)。


**以下の性能値は記録当時の版・環境での観測で、この修正版の速度保証ではありません。**

## 全体像

```mermaid
flowchart LR
    subgraph ingest["API取り込み — ontology設定時に述語を検証"]
        direction TB
        I1("CSV / TSV / Markdownの表<br/>trikedb import")
        I2("エージェント経由(MCP)<br/>add_triple · set_node")
        I3("CLI add / Python API")
        I4("SPARQL INSERT / DELETE")
        I5("OWL推論の実体化<br/>inferred: true 付与")
    end

    subgraph store["ストア"]
        Y[("graph.yaml<br/>ローカル · s3:// · workspace統合")]
        H("健全性: check · audit · SHACL")
    end

    subgraph serve["提供"]
        direction TB
        S1("SPARQL 1.1 / パターン検索")
        S2("MCP — stdio / Streamable HTTP")
        S3("HTMLワークベンチ / GitHub Pages")
        S4("REST: POST /sparql")
    end

    C("AIエージェント(MCP)<br/>アプリ(REST)<br/>人(Web UI)")

    I1 --> Y
    I2 --> Y
    I3 --> Y
    I4 --> Y
    I5 --> Y
    Y --- H
    Y --> S1
    Y --> S2
    Y --> S3
    Y --> S4
    S1 --> C
    S2 --> C
    S3 --> C
    S4 --> C
```

## ファイル形式

YAMLファイル1枚がデータベース。`ontology` がグラフ文書の親で、述語・ノード・
トリプル・任意のワークフロー簡略記法をその中に定義します。参照するノードと述語は同じ
グラフ文書内に宣言します。空のグラフでも `predicates`・`nodes`・`triples` を空で用意します:

```yaml
ontology:
  predicates:
    PROVIDES: "SaaSベンダー -> 取り込みジョブ"   # 説明は「文書」
    # 形(shape)は「強制」される: 型の合わないノード同士に書かれたエッジは、
    # 保存して後で報告するのではなく、書き込み時点で弾かれる
    INGESTS_TO: {description: "ジョブ -> テーブル", domain: job, range: table}
  nodes:
    salesflow-crm: {type: saas, label: SalesFlow, url: "https://...", plan: enterprise}
    crm-sync-job: {type: job, label: CRM sync job}
    RAW_CRM_CONTACTS: {type: table, label: Raw CRM contacts}
  triples:
    - {s: salesflow-crm, p: PROVIDES, o: crm-sync-job}  # コンパクト形式
    - s: crm-sync-job                                    # 追加のキーは
      p: INGESTS_TO                                      # すべてエッジ属性になる
      o: RAW_CRM_CONTACTS
      schedule: hourly
      prov: "design_doc.md"
```

採用を勧める慣習: `prov:`(事実の出典)、`deprecated: true`(破線描画)、
変更イベントは変えたノードを主語にした `AFFECTED_BY` トリプルで書き、
`at:`(いつ)・`by:`(誰が)・`state:`(どの状態にしたか)を付ける。

`at:` は従来どおりYAMLで使えます。RDFへ投影すると、ISO日時はイベントの
`prov:atTime` として、日付だけの値は精度を勝手に時刻へ補わず
OWL-Time の `time:Instant` / `time:inXSDDate` としても出力します。
`valid_from:` / `valid_to:` を付けた場合は、イベントの適用期間を
`time:Interval` と開始・終了の `time:Instant` に投影します。元の属性も
TrikeDB名前空間の注釈として残るため、既存の `t:at` クエリはそのまま使えます。
SOSAは観測そのものを表す語彙なので、通常の変更イベントを自動的にObservationとは
見なしません。

これらは `add()` ではなく `act()` で書く: 時刻を打ち、イベントを追記し、
そのアクションが残した状態へノードを移す — までを1回の書き込みで行う。
イベントの同一性には時刻が含まれるので、同じアクションを2回実行すれば
記録は2件残る — ログへの追記がログを消すことはない。

述語の宣言は、説明(ただのコメント。何も検証しない)にも、形(`domain` =
主語に許されるノード型、`range` = 目的語に許される型)にもできる。形は
すべての書き込み経路 — `add`・`act`・SPARQL `INSERT`・MCPツール・CLI —
で強制される。検証されるのは端点の型が分かっている場合だけ(型はエッジの
後から書かれることも同じくらい多い)で、`set_node` は同じ検証をノード側
から行う。どちらを先に書いたかで、グラフがオントロジーに従うかどうかが
決まることはない。どの書き込み経路でもまだ検証しようがなかったものは
`audit` が `unchecked-link` として報告し、別経路で入り込んだ矛盾
(手編集、後から追加された宣言)はエラー所見になる。

形はアクションが「何と何をつなげるか」を言う。さらに2つのキーが
**いつ実行してよいか**と**誰が実行してよいか**を言う。ここが型検査では
届かない半分だ — 発送前に配達された注文はどの型にも違反しないし、
誰も承認していない値下げは型として正しい:

```yaml
ontology:
  predicates:
    SHIPPED_FROM: {description: "order -> depot", domain: order, range: depot}
    DELIVERED_TO:
      description: "order -> where it was handed over"
      domain: order
      range: region
      requires: SHIPPED_FROM     # これが先に起きていなければならない
      by: courier                # そしてこれが実行してよい人
  nodes: {}
  triples: []
```

`requires` は、書こうとしているアクションより後でない時刻に、そのアクション
が**触れている**何かに対してすでに起きていなければならない述語を指す。
リストで書けば全部が条件になる — 言葉どおりの意味だ。「主語である」ではなく
**触れている**なのは、promotion がアクションの対象を辺の一方の端から
もう一方へ動かすからで、しかも両方向に動く:

- *要求される側のイベント*が promote される — 理由と承認者つきの廃止は
  `RET-0007 RETIRED "Copper Kettle"` と書かれ、ケトル自身は `RETIRED` を
  持たないまま残る
- *アクション自身*が promote される — `MIT-0007 MITIGATED INC-2025-01` は
  緩和策を自分自身の主語にするが、たった今作られた緩和策に聞ける履歴はない。
  先に起きていなければならないインシデントは、辺の向こう側にいる

だから `history()` がノードを読むのと同じように、両方の辺の両端が読まれる。
どちらかを主語だけに絞れば、まさに promotion が存在する理由になっている
ケースで前提条件が効かなくなる。時刻を持たないアクションは即座に拒否される
— そうでないと「より前」が誰にも答えられない問いになる。

前提条件はメンバーグラフをまたぐ。デモでは `SHIPPED_FROM` が `PLACED_BY` を
要求すると宣言されていて、この2つは別々のファイルにある — 注文の話が
揃うのは union の側であり、`audit` が読むのもその union だ。

`by` は実行者のノード型を指し、`by=` 属性と照合される。宣言すると実行者が
必須になる — 誰も署名していないアクションは、型としては正しい監査証跡の穴だ。

### 複数ステップにまたがる条件

1本の辺では、何がそのアクションを正当にするのか言い切れないことが多い。
「レビューを書いてよいのは、それを買った人だけ」は `PLACED_BY` と
`CONTAINS` の結合で、間に挟まる注文はレビューのどちらの端からも名指し
されていない。だから単一の辺の検査ではそこに届かない。名前の代わりに
`(s p o)` パターンでステップを書けば、共有する変数で結合される —
`?s` と `?o` はアクション自身の両端を指す:

```yaml
ontology:
  predicates:
    REVIEWED:
      description: "customer -> product they rated"
      domain: customer
      range: product
      requires:
        - "?order PLACED_BY ?s"
        - "?order CONTAINS ?o"
  nodes: {}
  triples: []
```

必ず引用符で囲むこと: YAMLのflowスタイルでは先頭の `?` は明示キーの
マーカーになる。`requires` の1項目は1語か3語で、それ以外は宣言を読んだ
時点で拒否される — 何にも一致しようのない述語名として黙って抱え込むより
そのほうがいい。

時計はすべてのステップに効く。日付を持たないステップ — ここでは
`CONTAINS` — は「その日に起きたこと」ではなく「すでに真であるもの」と
して扱われる。条件が満たされないとき、メッセージは**どのステップ**が
空だったのか、そしてそれが「その時点で空」なのか「そもそも空」なのかを
名指しする。3ステップの条件は、どこで壊れたか言ってくれなければ
デバッグできないからだ:

```
REVIEWED is declared to require (?order PLACED_BY ?s; ?order CONTAINS ?o)
first, but for (TC-1008 REVIEWED Cast Iron Skillet 26cm) nothing
satisfies (?order CONTAINS ?o) at all
```

その顧客は実在し、その商品も実在し、型はどちらも正しく、日付も筋が通って
いる。型検査はこれを通す。条件は通さない。

### 答えがまだ確定していないとき

`requires` は**単調(monotone)**だ: トリプルを増やせば条件は満たされうるが、
壊れることはない。だから、組み立て途中のグラフで条件が満たされないのは
「まだ書かれていない証拠」であって違反ではない — 拒否することについて
間違いうるのは、拒否する**タイミング**だけだ。

それが、どの検査をどこに置くかを決めている。トリプル自身で決着がつくもの
— `by=` の欠落、時刻のないアクション — は書かれた場所で拒否される。
後から何を書いても直らないからだ。グラフの残りを必要とするものも書かれた
場所で拒否される。**ただしバッチが開いている間は別**で、そのときグラフは
まだ組み立て中だ: 問いは保留され、出口でもう一度尋ねられる。そこでは
グラフが揃っていて、答えが確定している。どちらにせよ省略されるものはなく、
例外が届く瞬間だけが動く。だから一括ロードは、行の順序が結果を左右する
ことなく条件を強制できるし、失敗すればブロック全体がロールバックされ、
中途半端に適用されたインポートが残ることはない。

どちらも `domain`/`range` と同じ2段構えの規律に従う: `add` と `act` は
目の前のグラフで決着がつくものを拒否し、残りは `audit` が完成したファイルを
読んで見る — 書き込み経路が呼ぶのと同じ `_unmet` を呼ぶので、2つが食い違う
ことはない。`precondition-unmet`・`action-has-no-actor`・
`actor-contradicts-declaration` はエラー、`unchecked-actor`(まだ誰も型を
付けていない実行者)は警告。読み込みが行の順序で拒否されることはない。
何が先だったかは時計が決める。

条件は述語ごとに、**さらに**両端のノードごとに索引される。だから片方の端が
すでに分かっているステップは、それに触れるひと握りのトリプルへ直行する。
2ステップの条件の検査コストは、グラフが1千トリプルでも20万トリプルでも
およそ50µs だ — `audit` のときだけでなく、すべての書き込みで強制しても
割に合うのは、これが理由になる。

エッジ属性は**SPARQLで引ける**: 属性付きトリプルは標準のRDF具体化
(reification — `rdf:subject/predicate/object` を持つstatementリソース+属性)
としてもエクスポートされるので、運用の金脈(note・prov・schedule)を
「読む」だけでなく「絞り込んで結合」できる:

```sparql
# 特定のドキュメント由来の事実を全部
SELECT ?s ?p ?o WHERE {
  ?st rdf:subject ?s ; rdf:predicate ?p ; rdf:object ?o ;
      t:prov "design_doc.md" }
```

`db.sparql()`・`trikedb sparql`・MCPの`sparql`ツール・HTMLコンソールの
どこでも同じに動く(`rdf:` は全箇所でpre-bound)。合成reificationはedge属性から生成します。UPDATE WHEREで読めますが、その削除は拒否します。明示的にINSERTしたRDF statementは通常の事実として保存します。

**workspaceファイル**は複数グラフを読み取り専用でunionする:

```yaml
graphs:                # ローカルパスとリモートURLは混在可
  finance:  finance.yaml
  platform: s3://team-bucket/kg/platform.yaml
```

union内の各トリプルには出典グラフ名が `graph:` 属性として付き、
同名ノードはグラフ間で自動的にジョインされる。書き込みは拒否され、
メンバーグラフへの案内が返る。

**unionは自分でメンバーを読んで合成せず、`TrikeDB` に組ませること。**
unionの中身を決める細部が3つあり、どれかを間違えても**エラーは出ない** —
グラフが元のファイルより少し貧しくなるだけになる:

- **ノードプロパティはノード単位ではなくキー単位でマージされる。** 2つの
  メンバーで宣言されたノードは各**キー**の先勝ちなので、後のメンバーだけが
  持つ `description` も残る。先のメンバーのdictを丸ごと採ると、これが
  どこにもエラーを残さず消える
- **オントロジーは述語単位でマージ**され、説明は先のメンバーが勝つ
- **トリプルの `graph` 属性は workspace のキー**であって、メンバーの
  ファイル名やパスではない

自作したunionがtrikedbのものと一致しているかは `content_hash()` で安く
確かめられる。ハッシュが同じなら同じグラフ。


## プロパティとラベルの付け方

情報を付けられる場所は3つあり、使い分けるとグラフが綺麗に保てる:

| 場所 | 個数 | 付け方 | 向いているもの |
|---|---|---|---|
| **ノードプロパティ** | ノードごとにキー無制限 | `set_node()` / `trikedb node -a` | そのエンティティ自身の事実: `url`・`owner`・`schema`・`pii` など |
| **エッジ属性** | トリプルごとにキー無制限 | `add(..., **attrs)` / `-a k=v` | **関係についての**事実: `schedule`・`prov`・`deprecated`・`since` など |
| **トリプル追加** | 無制限 | `add()` | 他のエンティティと共有される値・クエリしたい値 |

ノードプロパティのうち3つのキーはUI上の意味を持つ(各1個):

```python
db.set_node("svc-etl-01",
    label="etl-bot",    # ワークベンチでの表示名(ノードIDはキーのまま — IDは改名しない。エッジが指しているため)
    type="bot",         # 色分けグループ+凡例
    level=2)            # フローレイアウトの列(全ノードに揃っているときだけ有効)
db.set_node("svc-etl-01", owner="data-platform", pii=False)   # set_nodeはマージ — キーは後からいつでも追加できる
```

```bash
trikedb node graph.yaml svc-etl-01 -a label=etl-bot -a type=bot -a pii=false   # true/falseは自動でbool化
trikedb node graph.yaml svc-etl-01          # そのノードの全情報(プロパティ+入出エッジ)を表示
```

**複数値はリストよりトリプルで。** ノードにリスト(`aliases: [Tokyo, TYO]`)
も持てるが、値を1本ずつトリプルにするとSPARQLで個別に引けて、グラフ間の
自動ジョインにも乗る:

```python
db.add("tokyo", "HAS_ALIAS", "TYO")     # SELECT ?a WHERE { t:tokyo t:HAS_ALIAS ?a } が効く
```

目安: **「ノード自身のメタ情報→プロパティ、共有される・数える・クエリする値→トリプル」**。
ノードプロパティはSPARQLからもリテラルとして見える(`?x t:type \"bot\"`)。
さらに述語もただの名前なので、述語自体にプロパティを付けることもできる
(`db.set_node("PROVIDES", since="2024")`)— これはRDF本来の流儀。

## Python API

```python
from trikedb import TrikeDB, Triple, OntologyError
db = TrikeDB("graph.yaml", ontology={...})   # autosave=True がデフォルト
```

変更は即ファイルに書き戻される — `add()` したものがそのままディスクにある
(CLIと同じ感覚)。ただし1回の変更ごとにYAML全体を書き直すので、大量投入は
`with db.batch():` で囲む(最後に1回だけ保存。それ以外はautosaveのまま)か、
`autosave=False` で開いて `save()` を自分で呼ぶ。数万トリプルを
autosaveのまま1件ずつ入れると二次で、分単位かかる。`batch()` なら秒で終わる。

| メソッド | 説明 |
|---|---|
| `add(s, p, o, **attrs)` | トリプルをupsert(同一s,p,oは属性マージ。イベントは時刻も同一性に含むので、同じアクションの2回の実行は2件のまま)。未宣言の述語、および宣言された `domain`/`range` に反するリンクは `OntologyError`。絶対URIの述語は例外(OWLメタ文用) |
| `act(s, p, o, state=, by=, at=, **attrs)` | アクションを実行する: 時刻を打ち(`at=` で上書き、省略なら今)、イベントを追記し、ノード `s` を `state` へ移す — 1回の書き込みで、全部起きるか1つも起きないか。マージではなく追記なので、同じアクション2回は2件の記録 |
| `history(name, p=None, *, incoming=True)` | そのノードに起きたこと全部、新しい順(同日の同着はファイル順で解決)。**双方向**: そのノードを*指している*イベントもそのノードの記録に属する。これがあるから、アクションを[目的語に promote する](#ファイル形式)ときに、そのアクションが触れたものを各自の履歴から切り離さずに済む。`incoming=False` にすると、そのノードが主語の分だけに絞れる |
| `state(name)` | ノードが今いる状態: `act()` が書いたプロパティ、無ければそのノード**自身**の最新イベントが残した状態。双方向ビューをあえて採らない — ノードを指すイベントは「それに何かが起きた」と言っているのであって「そのイベントの状態になった」とは言っていないので、`applied` を残した価格変更が承認者まで applied にすることはない |
| `declare_link(p, domain=, range=, requires=, by=, description=)` | 述語が何と何を繋ぐか、いつ実行してよいか、誰が実行してよいかを宣言し、以後それを強制する。`requires` には述語名、共有変数で結合する `(s p o)` パターン(`?s`/`?o` はアクション自身の両端)、またはその混在を渡せる。追加先のグラフを測り、既存のリンクやアクションが既に矛盾していれば例外。宣言は形の全体を言い直すものでパッチではない: 書かなかった分は取り下げられる |
| `remove(s=, p=, o=)` | パターン一致を全削除。削除数を返す |
| `triples(s=, p=, o=, **attrs)` | パターンマッチ。`None`=ワイルドカード、`*`/`?` glob、attrsは完全一致フィルタ |
| `query([patterns])` | `?変数` の複数パターン結合(SPARQL的BGP、依存ゼロ) |
| `sparql(q)` | SPARQL 1.1フル。読み取りはOxigraph、書き込みはrdflibで実行（速度の節を参照）。SELECT→行、ASK→bool、INSERT/DELETE→増減数。`t:`/`rdf:` pre-bound。ノード名は書いたままIRIになる — `t:調査工程` でそのノードを指せる。IRIに入れられない文字だけをエスケープするので、空白を含む名前は `<urn:trikedb:Baltic%20states>` と書く。ドットを含む項(`location.location.events`)もフルIRIが要る — SPARQLは短縮名の中のドットを数値として読む |
| `search(q, k=10)` | 意味検索(`[semantic]` extra): 綴りでなく意味で事実をランク付け。`score`/`kind`/`node`/`chunk`/`chunk_text` はペイロード側の予約キーで、同名の属性は `attr_<名前>` として保持される — 「認証まわりの注意点」がキーワード共有ゼロのkeypair/MFA事実を見つける。ベクトルは文単位でキャッシュされるので、1件足したグラフの再エンコードは1文だけ(下の「埋め込みキャッシュ」) |
| `find(question, where=None, k=10)` | ハイブリッド検索(`[semantic]` extra): 意味でのrecall→ハードな構造フィルタ(`where`: 必須ノードプロパティのdict、または `(name, props) -> bool` の関数)。`{node, props, facts}` のペイロードを返す |
| `update(q)` | SPARQL Updateを明示実行(`sparql`が書き込み形を委譲する先) |
| `subjects(p=, o=)` / `objects(s=, p=)` / `predicates()` / `nodes()` | 重複なしの項ヘルパー |
| `set_node(name, **props)` / `node(name)` | ノードプロパティ(キー数無制限。`label`/`type`/`level` はUIで意味を持つ)。SPARQLからリテラルとして参照可。既存の `type` の変更は拒否される(同名の別物が黙って上書きし合うため) — 意図的に変えるなら `replace=True` |
| `batch()` | コンテキストマネージャ。中では自由に変更し、抜けるときに1回だけ保存。`autosave=True` のままだと1変更ごとに全体を書き直すので、大量投入では二次になる |
| `import_file(path)` | CSV/TSV(s,p,oヘッダ)・Markdown(s/p/o表)・YAML・Turtle・N-Triples・JSON-LDをマージ |
| `read_file(path)` | ソースファイルが持つトリプルを、追加せずにdictで返す — `import_file` を2つに割ったもの。マージする前に中身を判定できる |
| `preview(incoming)` | その行がグラフに何をするかを、実際にはせずに返す: 1行につき判定1つ(`conflict` / `rejected` / `update` / `new` / `same`)と、その理由と対象トリプル。`add()` が走らせる検査を、同じ順番で走らせるので、プレビューが通った書き込みが後で落ちることはない |
| `extract_prompt(text, relevant_to=, limit=, prompt=)` | ドキュメント用の抽出プロンプトを「このグラフ」から組み立てる: 宣言済みの述語(使ってよいのはこれだけ)と、すでにあるノード名(この綴りを再利用する)。`relevant_to` を渡すと、先頭 `limit` 件ではなく意味検索で提示ノードを選ぶ(`[semantic]` extra)。`prompt` は `trikedb.prompts` の名前 |
| `extract(text, llm=)` | 同じプロンプトを、呼び出しとパースまで込みで。`llm` はプロンプトを受けてテキストを返す任意のcallable — 既定値は意図的に無い。候補行を返すだけで何も書かない。次は `preview()` |
| `declare(pred, characteristic)` | RDFS/OWL意味論の宣言: OWL `transitive` / `symmetric` / `functional` / `inverse_of:X`、または RDFS `subclass_of:X` / `subproperty_of:X` / `domain:X` / `range:X` — レビュー可能なトリプルとして保存 |
| `infer(apply=False)` | OWL-RL推論の実体化（RDFSの分類・階層＋OWLエッジを表面化、rdf/owlの内部ノイズは抑制）。`apply=True` で `inferred: true` 付きで追加 |
| `validate(shapes)` | pySHACLによるSHACL検証 → `(conforms, report)` |
| `audit()` | 健全性の所見(下記 `trikedb audit` 参照) |
| `content_hash()` | グラフ内容の安定指紋(HTML出力に埋め込まれる) |
| `to_html(path, title=, event_predicates=, layout=)` | インタラクティブワークベンチ(後述) |
| `to_rdflib()` / `to_jsonld()` | 相互運用エクスポート(RDF/SPARQLビュー) |
| `to_networkx(multigraph=True)` | プロパティグラフ投影(`[networkx]` extra): ノードのプロパティ＋エッジのlabel/属性を保持。同じファイルでnetworkxのアルゴリズム(最短経路・中心性)が使える |
| `TrikeDB(path, read_only=True)` | 読み取り専用で開く。全ての変更が例外になる。`reload()` 後も維持される |
| `TrikeDB(path, validate_on_load=True)` | 手編集YAMLの未宣言述語を含むauditエラーを拒否。既定のloadは修復可能なまま |
| `trikedb validate-nested FILE` | ネスト形式のトリプル・workflow・agent出力の参照先が宣言済みノード／述語かを検査。audit・SHACLとは別 |
| `TrikeDB(path, sparql_engine="rdflib")` | SPARQLエンジンを固定する。既定は `[oxigraph]` が入っていれば oxigraph |
| `save(path=)` | YAML書き込み(ローカル/リモートURL)。`autosave=True` なら変更のたびに自動 |
| `.workspace` / `.read_only` / `.ontology` / `.path` | 状態属性 |

## CLI

APIでできることは全部CLIでもできる(`pip install trikedb` または `uvx --from trikedb trikedb ...`)。コマンド名は `trikedb` と、短い `trike` の2つが入る（同じもの。`trike ui` と `trikedb ui` は同じ）:

| コマンド | 用途 |
|---|---|
| `trikedb init FILE [--template NAME] [--list] [--force]` | 最初に空のファイルを見ずに済むよう、出発点になるグラフを書き出す |
| `trikedb add FILE S P O [-a k=v]...` | 属性つきでトリプル追加 |
| `trikedb rm FILE [-s] [-p] [-o]` | パターン一致を削除 |
| `trikedb query FILE -w "?s PRED ?o" [-w ...]` | パターン結合(表 or `--json`) |
| `trikedb sparql FILE "SELECT/INSERT..." [--base IRI]` | SPARQL 1.1読み書き(書き込みは永続化) |
| `trikedb search FILE "クエリ" [-k N]` | 意味検索 — 事実とノードを意味でランク付け(`[semantic]` extra) |
| `trikedb import FILE SRC... [-n\|--dry-run] [--json] [--shapes SHAPES.ttl] [--base IRI]` | CSV/TSV/Markdown/YAML/Turtle/N-Triples/JSON-LDをマージ。`--shapes` は指定したbase IRIで保存前に候補全体を検証。`--dry-run` は書き込みなしで差分を表示。両オプションは併用不可 |
| `trikedb extract FILE DOC [-o OUT] [--relevant-to TEXT] [--limit N]` | このグラフ自身の述語とノードから組み立てた抽出プロンプトを出力する。何も呼び出さない — モデルはあなたのもの。`DOC` は `.docx` かテキストファイル。`.docx` は zip を開いて読むだけなので依存は増えず、見出し・箇条書き・表は Markdown として残る |
| `trikedb node FILE NAME [-a k=v]...` | ノード表示(プロパティ+入出エッジ)/プロパティ設定 |
| `trikedb ontology FILE [--set P=desc] [--link P=domain>range]` | 語彙の表示/拡張。`--link INGESTS_TO=job>table` は形を宣言し、以後強制する。どちらの側も空でよく、`a\|b` で複数型 |
| `trike act FILE S P O [--state] [--by] [--at] [-a k=v]...` | やったことを記録する: ノードは新しい状態に移り、ログには実行が残る |
| `trike history FILE NAME` | そのノードに何が起きたかを新しい順で、いま何の状態かと一緒に |
| `trikedb stats FILE` | 述語別トリプル数・ノード数 |
| `trike ui [FILE]` | ワークベンチをブラウザで開く。ファイル指定は省略可: `workspace.yaml` か `graph.yaml` があればそれ、無ければディレクトリ内の唯一のグラフ、それも無ければ唯一のワークスペース（ユニオンは他を含むので競合候補ではない） |
| `trike ui generate [FILE] [-o] [--title] [--events P1,P2] [--layout auto\|flow\|free]` | 配布用にワークベンチを書き出す。(`trikedb html` も同じ動作のまま残してあるが、名前は `ui` の下に移した) |
| `trikedb turtle FILE [--base IRI]` | Turtleを標準出力へ |
| `trikedb jsonld FILE [--base IRI]` | JSON-LDを標準出力へ |
| `trikedb validate FILE SHAPES.ttl [--base IRI]` | SHACL検証。違反でexit 1(CI向き) |
| `trikedb infer FILE [--apply]` | OWL-RL推論。`--apply` でタグ付き永続化 |
| `trikedb check FILE [--html PATH]` | パース確認+HTML鮮度検出(埋め込みハッシュ照合) |
| `trikedb audit FILE [--json] [--strict]` | 健全性所見。errorでexit 1(`--strict`で警告も) |
| `trikedb mcp FILE` | stdioのMCPサーバー |
| `trikedb serve FILE [--host] [--port] [--token] [--oauth-issuer] [--public-url] [--oauth-audience] [--required-scope] [--actor-claim] [--stateless]` | UI + REST + Streamable HTTPのMCP |

`FILE` 引数はどれもローカルパス・`s3://`/`gs://`/`https://` URL
(`[remote]` extra)・workspaceファイルを受け付ける。

### テンプレートから始める

空のファイルは、間違ったファイルより始めにくい。何も映っていない画面には、
反論できる形がないからだ。`trikedb init` は語彙とノード型と数件の事実がすでに
入った小さなグラフを書き出す。だから最初の編集が「作り出す」ではなく
「直す」になる。

```bash
trikedb init --list                              # テンプレート一覧と、それぞれの用途
trikedb init                                      # グラフを作成
trikedb init graph.yaml --template agent-memory  # グラフの保存先を指定
trikedb connect codex                            # 選択されたグラフをCodexに登録
trikedb connect claude                           # Claude Codeに登録
trikedb init --mcp-client claude-code             # Claude Code用MCP設定も作成
trikedb init graph.yaml --template minimal --force   # 既存ファイルを上書きする
```

| テンプレート | 何のためのものか |
|---|---|
| `agent-memory` | エージェントが毎回間違える、自分たちのシステムの話 — ジョブ・テーブル・持ち主・似た2つのうち生きている方 |
| `service-map` | 誰が誰を呼び、誰が持っていて、どれが非推奨か |
| `decision-log` | 先に承認されていなければ記録できない変更。`requires` と `by` をアクション自体に付ける |
| `minimal` | 事実3件だけ。ここから積む |

必須のエージェント向け基本ルールはTrikeDBのMCPサーバーに組み込まれ、ツール呼び出し前に
サーバー指示としてクライアントへ渡される。グラフやMarkdownには保存されず、Ontology編集UIからは変更できない。
組織固有の追加ルールはグローバルプレイブックとしてグラフに定義でき、基本ルールの後に渡される。
`init`はデフォルトではMCPクライアント設定を作らない。プロジェクトディレクトリから
`trikedb connect codex` または `trikedb connect claude` を実行すると、インストール済みのクライアントCLIを使って登録する。
Codexはユーザー設定、Claude Codeはプロジェクトの`.mcp.json`を使う。以前からある
`--mcp-client claude-code`オプションも引き続き使える。ChatGPTではリモートMCPまたはSecure MCP Tunnelが必要。

`--force` なしでは、`init` はすでにあるファイルを上書きしない。ファイルが
データベースそのものなので、ここでの上書きは下書きを失うのではなく、
データベースを丸ごと失うことになる。どのテンプレートも `trikedb audit` を
きれいに通る。つまり、自分の検査を通るグラフの最短の実例でもある。

## 抽出: ドキュメントを入れて、レビュー済みの事実にする

グラフを埋める3つ目のやり方。手で事実を打つ、エージェントに入れさせる、
その次がドキュメントをそのまま渡すこと。これはコアの一部ではなくアダプタで、
`extract` は `db` の上にいて、呼ばれたときに import され、trikedb 自身の外を
import しない(テストで守られている)。ここでは何もモデルを呼ばない。呼ぶのは
あなたか、いま話しているエージェントか、貼り付ける先のチャット窓だ。trikedb が
出すのはプロンプトと、答えの判定のほうだ。

```python
rows = db.extract(text, llm=anthropic())   # または db.extract_prompt(text) を取って自分で呼ぶ
for f in db.preview(rows):                 # グラフに照らして判定。まだ何も書かれていない
    print(f["verdict"], f["triple"], f["detail"])

db.preview(db.read_file("answer.md"))      # 手元のファイルにも同じ判定を
```

プロンプトは、書き込まれる先のグラフから組み立てられる。それが全部だ。使える
述語はオントロジーが宣言した述語で、提示されるエンティティ名はファイルがすでに
持っているノードで、宣言された `domain`/`range` はそのまま行の形として入る。
語彙を当てずっぽうで作って後から直す抽出器は、間違えた分の事実をもう使い切って
いる。最初に語彙を渡された抽出器は、そもそも書かない。

`llm` はプロンプトを受け取ってテキストを返すcallableなら何でもいい。どのSDKでも
3行で包める。5種類を
[examples/advanced/extract_providers.py](https://github.com/RyutoYoda/trikedb/blob/main/examples/advanced/extract_providers.py)
に書き出してある。あるいは前半と後半をシェルから走らせて、あいだに人か
チャット画面を挟んでもいい:

```bash
trikedb extract graph.yaml report.docx -o prompt.txt # 好きなモデルに貼る
trikedb import graph.yaml answer.md --dry-run        # その答えが何をするか
trikedb import graph.yaml answer.md                  # 実際にやる
```

`report.docx` は特別扱いではない: ドキュメント引数は `.docx` かテキストファイルを
取り、`.docx` は zip を開いて中の XML を読むだけなので、何もインストールしない。
見出し・箇条書き・表は Markdown として残る。どの節の事実か、どの行が別々の事実かは、
抽出器が手にできる情報のほとんどだからだ。コメントと脚注は落とす — 余白の書き込みは、
人が決めないうちにトリプルになってはいけない。Google ドキュメントは Markdown で直接
書き出せる(ファイル → ダウンロード → Markdown)ので、そもそもこれは要らない。
Python 側では同じリーダーが `trikedb.importers.read_document(path)` で、
`extract_prompt` に渡すテキストを返す。

テキストファイルは UTF-8 として読む。BOM があればそれが宣言している符号化で読む —
Excel も メモ帳 も BOM を書くので、人が渡されがちなファイルは自分で名乗っている。
BOM が無くて UTF-8 でもないファイルは、推測で復号せず断る: 外した推測は文書を
「それらしい別物」に変えてしまい、エラーより悪い。エラーはファイル名と、変換する
`iconv` の1行を出す。

**文書そのものは事実のうちに入らない。** 文書の頭はファイル中でいちばん目立つ
文字列なので、モデルが真っ先にエンティティとして返してくる — そしてその行は、
後から直しようのない唯一の種類だ。ファイルの中身であるはずの人やシステムと
並んで、*ファイル*のノードがグラフに生えてしまう。だからプロンプトは頭を名指し
して「これは書くな」と言い、同じ規則を見出し・節番号・図表キャプション・「本書」
にも、そしてイベントにも適用する: 改訂履歴はイベント表とそっくりの見た目をして
いるが、イベントではない。頭は、文書が実際に届く形から読む — Markdown や Word の
任意の階層の見出し、Setext の下線、YAML / TOML の front matter、転送メールの
`Subject:`。正直に名指しできないときは推測せず何も返さない。Python 側では
その検出が `trikedb.importers.document_title(text)`、`graph_filename(title)` が
その頭のなる YAML 名で、この文書の事実を独立したグラフに置くならそこが置き場に
なる — グラフの中のノードとしてではなく。`trikedb extract` は両方を表示する。

`--dry-run` はそれ自体で価値があり、どのソースにも効く。判定は重い順で、
exit 1 になるのは `conflict` と `rejected` の2つ:

| 判定 | 意味 |
|---|---|
| `conflict` | その述語は `functional` と宣言されていて、主語はすでに別の目的語を持っている。類似度スコアではなく、オントロジーが証明できる矛盾。どちらかを選んで片付けるものではなく、人に投げる質問 |
| `rejected` | `add()` ならその行を拒否する — 未宣言の述語、`domain`/`range` に反する、`requires`/`by` が足りない — それを例外ではなく理由つきで報告する |
| `update` | 同じ事実がすでにあり、属性だけ違う。変わるキーがdetailに並ぶ |
| `new` | まだ無い。ただし同じ s/p/o が別の日付で既にある場合はdetailがそう言う。古い行の隣に増える前に、一度見る価値がある |
| `same` | すでにグラフにあり、変化なし |

モデルが書く行には必ず短い原文引用が `prov` に入る。おかげで幻覚の確認が、
別のモデルではなく部分文字列一致でできる。

プロンプト本文は `trikedb.prompts` にデータとして置いてある(`names()` /
`summary(name)` / `render(name, **fields)`)。抽出精度の変更が、人が読める
diffとして出てくるようにするためだ。制約つきプロンプトの比較対象である
制約なしのベースライン `triples-naive` も、スクリプトの中ではなくその隣に
置いてある。ケース・模範解答・採点器は
[evals/](https://github.com/RyutoYoda/trikedb/tree/main/evals) にある。
スコアは1つもコミットしていない。コミットされたスコアは、ある1日のある1モデルの
話でしかないからだ。

## MCP: エージェントのためのオントロジーレイヤー

ツール17個・サーバー定義は1つ・トランスポートは2つ:

| ツール | 種別 | 備考 |
|---|---|---|
| `sparql` | 読み書き | prefix `t:`/`rdf:` は事前バインド。更新は永続化 |
| `search` | 読み | 曖昧な質問のための意味検索(`[semantic]` extra) |
| `find` | 読み | ハイブリッド検索: 意味recall + 構造`where`フィルタ(`[semantic]` extra) |
| `match` | 読み | 属性つきパターンマッチ |
| `get_node` | 読み | プロパティ+入出エッジ |
| `history` | 読み | ノードのイベントを新しい順で、いまの状態つき |
| `ontology` / `stats` | 読み | 語彙(宣言された形も含む) / サマリ |
| `add_triple` / `set_node` / `remove_triples` | 書き | オントロジー検証つき・autosave |
| `act` | 書き | エージェントが「やったこと」を記録する: イベントを追記し、ノードを新しい状態へ移す |
| `import_source` | 書き | 決定論的ファイル取り込み |
| `extraction_prompt` | 読み | ドキュメントを渡すと、従うべき指示が返る — このグラフの述語と、すでにあるエンティティ名つき |
| `preview_triples` | 読み | 何かを書く前に1行ずつ判定する。抽出と追加のあいだの一段 |
| `add_triples` | 書き | 複数の事実をまとめて、全部か無か — 1行弾かれたら、書きかけの抽出は残らない |
| `agent_workflow` | 実行記録 | 宣言したワークフローを一覧・開始・進行・再開。詳しくは[Agent Workflow MCP](#agent-workflow-mcp) |

```bash
# ローカル(stdio) — エージェントのセッションが子プロセスとして起動
claude mcp add kg -- uvx --from 'trikedb[mcp]' trikedb mcp /abs/path/graph.yaml

# リモート(Streamable HTTP) — 1サーバーをチーム全員で
trikedb serve s3://team-bucket/kg/graph.yaml --port 8080 --token $SECRET
claude mcp add kg https://kg.internal:8080/mcp --transport http \
  --header "Authorization: Bearer $SECRET"
```

`trikedb serve` は1プロセスで3つの入口を提供する: `/`(常に最新の
ワークベンチUI)、`/sparql`(REST: `POST {"query": ...}` → JSON)、`/mcp`。

### 認証

方式は2つ。どちらも3つの入口すべてを保護する:

| フラグ | 中身 | 用途 |
|---|---|---|
| `--token SECRET` | 静的Bearerトークン1本 | スクリプト、CI、信頼できるネットワーク内 |
| `--oauth-issuer URL` | 自社IdPに委譲するOAuth 2.1 (`[oauth]` extra) | claude.ai / ChatGPT のUI、ユーザー単位の識別 |
| `--actor-claim CLAIM` | 呼び出し元を名指すJWTクレーム(既定: `sub`) | アクションを読める名前で署名する |

```bash
pip install 'trikedb[serve,oauth]'
trikedb serve graph.yaml \
  --public-url   https://kg.example.com \
  --oauth-issuer https://idp.example.com/ \
  --required-scope kg:read
```

trikedbは**リソースサーバーに徹する** — JWTを検証するだけで発行はしない。
つまり認可サーバーもセッションストアもユーザーテーブルも運用しなくていい。
初回リクエスト時にissuerのメタデータ
(`/.well-known/openid-configuration`、無ければ
`/.well-known/oauth-authorization-server`)を引いてJWKSをキャッシュし、
以降は各トークンの署名・`iss`・`exp`・`aud` を検証する。

- **audience** の既定値は `<public-url>/mcp`。クライアントがRFC 8707の
  `resource` パラメータとして送る正規MCP URIそのもの。IdP側でこの `aud` を
  発行させるか、IdPが使う識別子に `--oauth-audience` を合わせる。
  **他サービス向けに発行されたトークンでグラフを開かせない**ための検証で、
  ここを省くと意味がない。
- **スコープ** は `scope` と、IdPによって使われる `scp` / `permissions`
  クレームから読む。`--required-scope` は各々強制され、足りないトークンには
  何が不足かを添えて `403 insufficient_scope` を返す。
- **ディスカバリ** は `/.well-known/oauth-protected-resource/mcp` (RFC 9728)
  に自動で生え、トークン無しでも到達できる。`/mcp` への未認証リクエストは
  そこを指す `WWW-Authenticate` 付きの `401` を返し、これがコネクタの
  ログイン導線になる。
- **クライアント登録** はIdP側の仕事で、trikedbは一切関与しない。Dynamic
  Client Registration対応なら一番楽。MCPクライアントはClient ID Metadata
  Documentや手動発行のclient IDも受け付ける。
- **身元は門であると同時に署名。** `/mcp` 経由で書かれたアクションの `by` は
  トークンから埋められ、他人を名乗る `by` は拒否される →
  [アクションは誰によるものか](#アクションは誰によるものか)

#### アクションは誰によるものか

`by` は「誰がやったか」を言う属性で、
`declare_link("APPROVED_BY", by="approver")` は「承認者しかできない」という
宣言だ。認証のあるトランスポート越しでは、trikedbは呼び出し元が書いた文字列を
信じるのではなく、`by` を自分で埋める:

| 状況 | `by` はどうなるか |
|---|---|
| OAuth下の `act` で `by` 省略 | 呼び出し元の身元が刻まれる |
| OAuth下の `act` で `by` が他人 | `OntologyError` — 書き込み自体が拒否される |
| OAuth下の `add_triple`、`by` を宣言した述語 | 呼び出し元の身元が刻まれる |
| OAuth下の `add_triple`、素の述語 | 付かない — 事実は行為ではない |
| 静的 `--token` / stdio / ライブラリ利用 | 従来どおり。渡した通り、渡さなければ付かない |

トークン中の身元(`auth0|ryuto`)はグラフが人を呼ぶ名前ではないので、
`subject` ノードプロパティで両者を対応させる:

```yaml
ontology:
  predicates: {}
  nodes:
    Rune Halvorsen: {type: approver, subject: "auth0|ryuto"}
    crm-sync-job: {type: bot, subject: "auth0|bot"}
```

- 刻まれるのは対応したノードの**名前**で、宣言された `by` が照合されるのは
  その `type`。だから上のbotのトークンは `APPROVED_BY` を書けない —
  名前を間違えたからではなく、名前を渡さず、持っている名前が `bot` だから。
- どこにも `subject` が無い身元はそのまま刻まれる。設定ゼロでも署名付きの
  イベントは残る。ただし署名はIdPのsubjectになる。
- 2つのノードが同じ `subject` を主張するのはエラー。どちらかに転ぶのではない
  — 1つの身元は1人の行為者。
- `--actor-claim email` にすれば `email` クレームで署名する。設定した
  クレームを持たないトークンは `sub` にフォールバックせず明確に拒否する。
  「時々だけ別種の名前になる署名」は署名が無いより悪い。
- **対応表は認証された呼び出し元には書けない。** リクエストが身元を帯びて
  いる間、`subject` プロパティ付きの `set_node` は拒否される。自分に名前を
  付けられる行為者は行為者ではないからだ。オントロジーと同じキュレーション
  対象データとして扱う。

#### IdPに求める条件

OAuth 2.1 / OIDC のプロバイダなら何でも動く。trikedbにベンダー固有の実装は
入っていない。条件は4つで、それぞれコマンド1本で確認できる:

| 条件 | 確認方法 |
|---|---|
| issuerでメタデータを公開している | `curl -s https://idp.example.com/.well-known/openid-configuration \| jq '{issuer, jwks_uri, registration_endpoint}'` |
| アクセストークンを非対称鍵(RS256/ES256/PS256)のJWTで署名する | トークンがドット区切りの3パートになっていること。不透明な文字列ならIdPがどのAPI向けか判断できていない |
| `aud` に `<public-url>/mcp` を入れる | 実物をデコードする: `python -c "import jwt,sys;print(jwt.decode(sys.argv[1],options={'verify_signature':False}))" "$TOKEN"` |
| MCPクライアントがclient IDを取得できる（そのクライアントが対応するDCR / CIMD / 手動登録） | 上のメタデータの `registration_endpoint`、またはプロバイダのアプリ一覧 |

プロバイダごとの違いは、これらが管理画面のどこにあるかだけ。**トークンが
JWTでなく不透明な文字列で返る**なら「デフォルトaudience」に相当する設定を
探すこと(大半はこれが原因)。**動的登録されたクライアントが拒否される**なら、
サードパーティアプリ向けのデフォルト権限設定が別にないか探すこと。API側で
「全アプリを許可」にしても、自分で登録したクライアントは対象外という
プロバイダが多い。

trikedb側はトークン無しで確認できる:

```bash
curl -s  https://kg.example.com/.well-known/oauth-protected-resource/mcp | jq
curl -si https://kg.example.com/mcp -X POST -d '{}' | grep -i www-authenticate
```

1つ目に自分のissuerが並び、2つ目が1つ目を指していれば正しい。

#### うまくいかないとき

| 症状 | 原因 | 対処 |
|---|---|---|
| 正しそうなトークンで `401` | `aud` / `iss` / `exp` の不一致 | 上のコマンドでデコードする。`aud` は `<public-url>/mcp` と一致必須、違うなら `--oauth-audience` |
| `403 insufficient_scope` | `--required-scope` が足りない | IdPでそのスコープを付与するか、フラグを外す |
| ログイン成功**後**に `421 Misdirected Request` | `Host` ヘッダが信用されていない | `--public-url` を渡す。認証エラーに見えるが違う |
| ログイン画面まで到達しない | ディスカバリかクライアント登録の失敗 | 上の `curl` 2本を実行し、`registration_endpoint` を確認する |

リモートMCPクライアントは公開HTTPSエンドポイントを要求する。`localhost` に
は繋がらないので、開発中はトンネルを挟むこと。なお `--public-url` は同時に
SDKのDNSリバインディング対策の許可リストにもそのホスト名を入れる(既定では
localhostしか信用しない)。**プロキシやトンネル越しの構成なら、OAuthの有無に
関わらず**このフラグが必要。

### デプロイ

サーバーはローカル状態を持たない1プロセスなので、コンテナが動く場所なら
どこでもよい (Cloud Run / ECS / Fly / VM):

```dockerfile
FROM python:3.12-slim
RUN pip install --no-cache-dir 'trikedb[serve,oauth,remote]'
CMD trikedb serve "$GRAPH" \
      --host 0.0.0.0 --port "$PORT" \
      --public-url "$PUBLIC_URL" \
      --oauth-issuer "$OAUTH_ISSUER" \
      --required-scope kg:read
```

```bash
GRAPH=s3://team-bucket/kg/graph.yaml
PUBLIC_URL=https://kg.example.com
OAUTH_ISSUER=https://idp.example.com/
```

外すと分かりにくい壊れ方をするのが3つある:

- **`--host 0.0.0.0`** — 既定はループバックに束縛するため、コンテナの外から
  到達できない。
- **`--public-url` は任意ではなく必須** — リクエストはロードバランサの
  ホスト名を `Host` ヘッダに載せて届く。指定しないと**認証が成功した後**に
  `421` で拒否される。デプロイ時にURLが決まるプラットフォーム(Cloud Run)は、
  URLを知るための1回目と、それを反映する2回目でデプロイが2回要る。
- **エージェントに書かせるならグラフはリモートストレージに置く**
  (`s3://` / `gs://` / `https://` — `[remote]` extra)。コンテナの
  ファイルシステムは揮発するので、`COPY` で焼き込んだグラフは次のデプロイで
  書き込みが全部消える。リモートなら複数レプリカで1つのグラフを共有できる。
  書き込みは last-write-lands なので、単一レプリカに寄せるか、gitレビュー
  経由のバッチに寄せること。

#### `--stateless`

既定のMCPトランスポートは初回リクエストで `Mcp-Session-Id` を発行し、以降の
全リクエストでそれを返してくることを期待する。このセッションは1プロセスの
メモリ上にしか無いので、2つの構成が壊れる:

- **レプリカが複数あるとき。** レプリカAで張ったセッションはレプリカBには
  存在しないため、ロードバランサ配下だとランダムに
  `400 Bad Request: Missing session ID` が返る。
- **セッションを持ち回らないクライアント。** ヘッダをエコーしないMCP
  クライアントは、接続直後に同じ400を受け取る。サーバー側の障害に見えるが
  違う。

`--stateless` はセッション管理をやめ、各リクエストを独立したトランスポートで
処理する。どのレプリカでもどのリクエストにも答えられ、ヘッダを持ち回る必要も
なくなる。MCPツールの動作にセッションは不要なので、失うのはSSEの再開機能だけ。
認証には影響しない（トークンは毎回検証される）。

レプリカを複数立てるとき、またはこの400から抜けられないクライアントに
当たったときは、このフラグを使う。

#### 同時書き込み

保存はファイル全体を書き直します。ローカルはロック下で内容ハッシュを比較し、S3は条件付きETagで競合を検出します。古い版からの保存は`ConcurrentWriteError`となり、MCPは読み直して依頼された変更を再試行します。

制約が2つある:

- **他のリモートファイルは後勝ち。** `gs://` `az://` `https://` は条件付き保存に
  未対応。同じホスト・ユーザーのTrikeDBプロセスはローカルlockで協調するが、
  lockを使わない外部エディタと保存が同時なら競合は残る。
- **長時間動くリモートのレプリカは変更を毎回見ない。** MCP/RESTはローカル
  ファイルをリクエスト前に確認する。リモートは書き込み競合か明示的なreloadまで
  メモリ上の状態を保持する。

## エージェントはどう読み分けるべきか

アクセス手段は3つで、**質問の形**で選ぶ — 競合ではなくカスケードに合成する:

| 手段 | 向いている質問 | 保証 |
|---|---|---|
| **ファイル丸読み** | 「何がある?」「規約は?」— 何を聞くべきかまだ不明な段階 | 全部見える(〜1kトリプルまで快適) |
| **`query` / `sparql`** | 「Xにアクセスできるのは誰?」— 語彙(述語名)を知っている | 決定的・網羅的 |
| **`search`** | 「認証まわりの注意点は?」— ノード名も述語名も知らない | ランク付き候補(保証なし) |

曖昧な質問のカスケード: **`search`で足がかり → `sparql`/`match`で裏取り・
展開 → 回答**。意味検索は索引、SPARQLは証明 — 検索ヒットだけを根拠に
事実を断定しない。小さいグラフなら最初の段は丸読みで代替できる。
(各段のサイズ上限の実測は [SCALING.md](SCALING.md) 参照。)

## HTMLワークベンチ

`to_html()` / `trike ui generate` は単一HTMLを生成する。通常はvis-networkと
OxigraphをCDNから読み込む。Pythonの `offline=True`、または
`trike ui generate --offline`（旧 `trikedb html` でも可）では、固定バージョンの
JS/WASMとライセンス表示を埋め込む。ファイルは大きくなるが、SPARQLを含め
ネット接続なしの `file://` から動く。

ヘッダーには同梱のTrikeDBロゴを表示し、横のグラフ名は `--title` または
`to_html(title=...)` で変更できる。ロゴは生成HTMLへ埋め込むため別ファイルは不要。

- 初期表示はグラフ全体。左の探索サイドバーに検索・workspace/type絞り込み・
  ワークフロー選択・ノード選択時の表示範囲を置き、右のパネルに選択対象の詳細を表示する。
  メニューボタンでサイドバーを畳める。ノードやワークフローへのフォーカス時も、
  範囲外のノード・線は消さずにグレー表示する
  サイドバーの見出しはブラウザ言語が日本語なら日本語になり、`?lang=ja` でも指定できる
- 右上の歯車メニューで言語、ライト/ダーク、ノード形状、エッジ線を切り替える。
  初期表示は丸ノードと直線。イベント表示はダイヤ形のまま。メニューの「グラフガイド」から
  色や線の意味を確認できる
- 初回はライト表示。切替後のテーマは保存され、URLの `?theme=light` / `?theme=dark`
  はそのページで保存済みの選択より優先する
- 関係フィルタ内の「関係の説明・ルールを見る」は定義一覧を開く。
  「高度な検索」にはSPARQL編集と検索語からのクエリ作成を置く。
  後者は検索欄への入力後に使え、主語・関係・目的語を対象に実行する
- 500ノード超のグラフは全体表示で全ノード・関係を残し、線のラベル・矢印・影は
  フォーカス時だけ描く。ドラッグ・ズーム中は線の描画を一時停止する。
  ノード選択時の範囲は初期値2段で、欄を空にすると制限なしになる
- 関係カードは述語の英語名の横に、左の関係フィルタは述語名の下に、
  同じ `ontology.predicates` の説明を表示する。
  例えば `NEXT_STEP: 次の工程へ進む` と書けば日本語の意味を併記できる。
  未宣言の述語は名前だけ表示する。長いイベントの `note` は折り畳んで全文を残す
- 一般グラフは力学配置、宣言済みワークフローは左→右フロー
  (`--layout auto` は工程順が定義されたグラフだけフロー配置)。
  workspaceでは各グラフが格子のセルに島として並び、グラフ別フィルタチップ付き
- ノードクリック → 詳細パネル(全プロパティ、URLはリンク化、入出エッジ)
- 凡例クリックで絞り込み: ノードtypeのチェックON/OFFでノードを、
  述語スウォッチのクリックでエッジを表示/非表示(グラフチップと併用可)
- 全文検索: ノードID・ラベル・プロパティ・エッジ属性・自由文ファクトを横断。
  入力中に件数表示、Enter/Shift+Enterでヒット巡回、**text2sparql** ボタンで
  検索語をCONTAINSクエリに変換してコンソールで編集続行
- ブラウザ内SPARQLコンソール(Oxigraph WASM、初回使用時にCDNからロード)。
  `SELECT` の結果にグラフのノードがあれば、そのノードを起点に左の表示範囲で
  指定した段数までのノードと関係だけを表示する。0なら結果のノードだけ。
  結果表はグラフの上に残す。「← 全体に戻る」で絞り込みを解除する。
  `ASK` やグラフのノードを含まない結果はグラフを絞り込まない
- アクションレイヤー: 時刻属性(`at:`・`when:`・`date:` など)付きのトリプルは
  主語ノードの変更イベント。ノードのラベルに最新の `state:`、詳細パネルに
  履歴を新しい順で表示する。入ってくるイベントも含まれ、`←` が付く。
  イベント自体は**起きた場所** — 2つのオブジェクトを結ぶ線の上 —
  にアクション色で描かれ、ラベルは日付と残した状態になる。線をクリックすると
  それがぶら下がっているノードが開く。同じイベント群は画面下部に時系列の帯
  としても読める — グラフを読むだけでは得られない並び — 。`events` ボタンで
  畳んだり戻したりでき、その見出しをクリックするとログ全体がパネルに開く。
  それ自体が実体でないイベント本文は赤いダイヤで描かれる。それは完成した形
  ではなく、そのイベントを promote せよという合図(`--events AFFECTED_BY` で
  どの述語を数えるか固定できる)
- ライト/ダーク切替(保存される)、`trikedb check` 用のコンテンツハッシュ埋め込み

## Agent Workflow MCP

標準の MCP サーバーに `agent_workflow` ツールを1本追加する。既存ツールは変更しない。
`workflow` / `process_step` ノードと `HAS_STEP` / `NEXT_STEP` 関係を読み、
`ontology.workflows:` の簡略記法でも、保存後の正規化された形式でも動作する。
各工程の `agent:` には使用ツール `tools`、開始条件 `entry`、成果物 `outputs`、
完了条件 `gates` を宣言できる。gate の種類は `test`、`e2e`、`review`、`manual`。

操作は `prepare_task(query)`、`list(task_id)`、`select(query, task_id)`、`recommend(query, task_id)`、`start(workflow_id, task_id)`、`next`、`execute_step`、`complete`、`choose`、
`skip`、`read_skill`、`read_playbook`、`resume`、`export_rdf(run_id)`。`export_rdf` は
実行の操作記録をPROV-O/P-PlanのTurtleで返す。呼び出し引数、タスク本文、成果物本文、
証拠リンクは含めず、呼び出し元は安定したSHA-256仮名で表す。新しい記録は実行ごとに
追加される。既存の実行も読み込めるが、機能追加前の操作履歴は復元できない。
`select` はSPARQL（既定はPyOxigraph）でワークフローと工程の関係を取得し、ID・ラベル・概要・工程名をPythonで字句照合して候補と
一致語を返し、実行は開始しない。`complete` には全成果物の参照先と、各 gate の
`pass` と証拠の参照先が必要。通常の分岐は並列の必須作業。工程に
`next_mode: choose_one` を宣言すると、完了後に `choose` で接続先を一つ選び、
理由を残せる。選ばなかった経路はスキップとして記録される。`skip` は
`agent.skippable: true` と宣言した実行可能な工程だけに使え、理由が必須。
定義変更後の実行は閲覧できるが続行できず、新しい実行を開始する。

候補照合は軽量な字句ヒューリスティックで、意味検索や日本語形態素解析ではありません。
日本語の文字ペアが断片的に一致する場合もあるため、一致語を確認して選択してください。

### 述語は自由に定義できる。agent workflow との連携は一部だけ

`ontology.predicates` に宣言した述語は、そのグラフで使う語彙です。TrikeDB共通の
固定リストではありません。`READ`、`WRITES_TO`、`REFERENCES`、`FOLLOWS`、
`DOCUMENTED_IN`、`HAS_CONVENTION`などの関係もグラフに保存されます。エージェントは
`match` / `sparql` で必要な関係を取得し、述語の説明やつながりを判断材料にできます。
通常の述語だからエージェントに見えない、という意味ではありません。ただし、関係があるだけで
`agent_workflow` が操作を強制したり、その関係を実行計画に自動追加したりはしません。

`agent_workflow` と連携する名前は用途が決まっています。`HAS_STEP` / `NEXT_STEP` は
ワークフローの工程と順序を定義します。工程から `USES` で結んだ `mcp_server` は利用可能な
接続先として工程情報に載ります。ホストが信頼済み実行器を設定している場合は、その接続先へ
`execute_step` で呼び出せます。接続情報・認証情報・ツール一覧そのものをYAMLが提供するわけでは
ありません。`USES` で結んだ `skill` は TrikeDB がMarkdownを読み込み、工程完了前に
配布済みであることを確認します。`READ_PLAYBOOK`（旧名 `HAS_PLAYBOOK`）で結んだ手順書も
TrikeDB がMarkdownを読み込み、実行・完了前に読取を求めます。これはW3C標準の述語ではなく、
TrikeDBの連携仕様です。それ以外の述語は、エージェントが問い合わせて解釈する自由なグラフ語彙です。

工程から `type: skill` のノードへ `USES` 関係を張ると、そのスキルは必須になる。
ノードにはグラフのディレクトリ内の `SKILL.md` 相対 `path`、またはフルコミットSHAで
固定したGitHubの `url` を指定する。`ready` に参照が現れ、
`read_skill(run_id, step_id, skill_id)` が本文を返し、ハッシュを実行記録に残す。
全必須スキルを取得するまで `complete` は拒否される。これは本文がMCP経由で渡った
ことの証明で、モデルが手順を守った保証ではない。非公開GitHubの認証は実行環境の
`TRIKEDB_GITHUB_TOKEN` を使う。秘密情報はYAMLやスキル本文へ書かない。
実行環境にトークンがない場合、認証済みの `gh` CLI でも非公開ファイルを取得できる。

ワークフロー単位のMarkdown playbookは、`type: playbook` ノードにグラフの
ディレクトリ内にある相対 `.md` `path` と、任意の整数 `priority`（0〜100）を設定し、
`READ_PLAYBOOK` トリプルでworkflowへ接続する。既存グラフの `HAS_PLAYBOOK` も
互換のため引き続き読める。`recommend(query)` は工程と
関連playbookのラベル・説明・Markdown本文を検索し、一致語・理由・優先度を返す。優先度は関連度が
同点の候補間だけに使い、実行は開始しない。workflowを選んで `start` した後、
各playbookを `read_playbook(run_id, playbook_id)` で読み込む。本文ではなく内容の
ハッシュを実行記録へ保存し、読取前の工程実行・完了を拒否する。これはMCPで本文を
渡した証明であり、エージェントが指示に従った保証ではない。必須条件は機械検証する
workflow gateに置く。MarkdownはUTF-8、200 KB以下で、グラフのディレクトリ外へ
出るパスやシンボリックリンクを拒否する。URLからの取得や参照スクリプトの実行はしない。
[架空のサンプル定義](../examples/advanced/agent_playbook.yaml)と
[Markdown](../examples/advanced/playbooks/sample-review.md)を参照。

ワークフロー選択より前に全タスクへ渡す共通ガイドは、workflowへリンクせず
`type: playbook` ノードに `scope: global` とグラフ内の相対 `.md` `path` を設定します。
任意の `priority`（0〜100）を指定すると、値の降順（同値はID順）で配布されます。
エージェントは最初に `prepare_task(query)` を呼び、Markdown本文と、認証済みの呼出者情報が
ある場合はその人に紐づく短時間有効な `task_id` を受け取ります。タスク文や本文は実行記録に保存しません。
本文が `prepare_task` の応答に含まれた時点で配布済みとして記録されます。
`recommend(query, task_id)` で候補を確認し、明示的に選びます。
共通Playbookがある場合、`list` / `select` / `recommend` / `start` は未指定・期限切れ・
再利用・古い `task_id` を拒否し、workflow選択をその `task_id` に記録します。
`start` は同じ `task_id` で候補として返されたworkflowだけを受け付けます。
開始した実行にはPlaybookのハッシュを記録します。
ファイルはUTF-8で各200 KB以下、合計1 MB以下です。記録が示すのはMCPがガイドを
配布したことだけで、モデルが実際に読んだことや従ったことまでは検証しません。またMCPの指示文だけで
ホストが全ての依頼にTrikeDBを呼ぶよう強制はできません。重要な条件は機械検証する
workflow gateに置いてください。[架空のサンプル](../examples/advanced/agent_global_playbook.yaml)。
共通Playbookがなければ、`prepare_task` は空配列と `task_id: null` を返し、既存の
`list` / `select` / `recommend` / `start` の動作は変わりません。

Cloudflare Workerサンプルでも利用できます。D1のタスクコンテキスト・実行記録用migrationを
適用し、`WORKFLOW_RUNS` bindingを有効にしてください。D1なしでは共通Playbookの準備と実行操作は
設定エラーになります。Workerがbundleするのはグラフから参照されたMarkdownだけで、リモートskillの
取得や外部MCPツールの実行はしません。詳細は[Worker README](../mcp/cloudflare-worker/README.md)。

共通Playbookはワークフロー選択前に使うため、意図的に未接続のrootノードです。`READ_PLAYBOOK`で
無理に接続しないでください。2.2.2では`audit`が`orphan-node`警告を出すことがありますが、エラーではなく
読み込みを妨げません。

通常の証拠はエージェントの申告として保存する。`test` / `e2e` の gate に
`verifier: junit` を宣言すると、`TRIKEDB_AGENT_WORKFLOW_EVIDENCE_DIR` 配下の
相対パスにある JUnit XML を読み、テストが存在して失敗・エラー・スキップがない
ことを確認する。`verifier: github_actions` では宣言した `repository` と
`subject_artifact` のコミットSHAが、成功済みの GitHub Actions run と一致する
ことをAPIで確認する。非公開リポジトリ用トークンは実行環境の
`TRIKEDB_GITHUB_TOKEN` に置き、YAMLには書かない。外部ツールや任意コマンドは
実行しない。工程の `agent.affects` には既存概念への想定変更
（`create` / `update` / `delete`）、`agent.executor` には MCP のサーバー名・
ツール名・入力名への引数対応を宣言できる。編集 UI から設定し、YAML 差分を確認できる。
定義だけで実際の変更は証明されない。`execute_step` は実行可能な工程に限って、
ホストが `build_server` に注入した信頼済み `workflow_executor` 経由で呼び出し、
二重実行を防ぐため事前に記録する。標準の `trikedb mcp` には外部 MCP 接続や
認証情報がなく、実行は拒否する。失敗・切断時は結果を `uncertain` とし、
無確認の再実行を拒否する。ツールの成功応答だけでは変更の実在は確認できない。
接続先の許可と結果の検証はホスト側の責任で、認証情報は YAML に書かない。
架空の[分岐サンプル](../examples/advanced/agent_workflow_decision.yaml)を参照。
厳格なゲートでは `workflow_id` と `required_jobs` を併記する。指定ワークフローの
同じ実行回で、列挙したジョブがすべて成功した場合だけ完了を認める。
実行記録は YAML と分けたローカル SQLite に保存し、コンテナでは
`TRIKEDB_AGENT_WORKFLOW_STATE_DIR` を永続ボリュームに設定する。OAuth では
本人の実行だけ再開できる。複数ホストで使うには共有ストアが必要です。
読み取り専用の Cloudflare Worker サンプルもこのツールを公開します。グラフYAMLと
globalまたはworkflowに関連付けたローカルMarkdownのプレイブックと、workflowから参照した
ローカルスキルをWorkerへ同梱し、実行記録はオプションのD1に保存します。D1なしでは、
global Playbookを持たないグラフに限り `list` / `select` / `recommend` を使えます。
外部MCPツールの実行とURL参照のスキルには対応しません。設定の詳細は
[英語の仕様](REFERENCE.md#agent-workflow-mcp)を参照。

## グラフをどこに置くか

storage層より上は「文書1本まるごと」しか要求しないので、置き場所は差し替え
可能で、それ以外は何も変わらない。SPARQL・MCPツール・SHACL・`to_networkx`
は、バイトがどこにあっても同じように振る舞う。

**オブジェクトストレージ** — `TrikeDB("s3://bucket/kg/graph.yaml")` は
fsspec経由で読み書きする(`[remote]` extra)。認証はAWS標準の認証チェーン
(環境変数・プロファイル・SSO・IAMロール)に委譲。trikedbは認証情報を一切
保存せず、バケットポリシーがそのままアクセス制御になる。`gs://` `az://`
読み取り専用の `https://` も、対応するfsspecバックエンドを入れれば同じ仕組み
で動く。

Snowflake・BigQuery・Databricksの既存テーブルを参照する場合は、別経路の[読み取り専用R2RML仮想グラフ](VIRTUAL_GRAPH.md)を使います。定義とマッピングはファイルに置き、元データはデータベースに残します。

## 速度

定義のYAML/JSONファイルはメモリに読み込みます。`.json` は読み込みが速い一方、差分を読みづらくします。R2RML仮想グラフはクエリ時に元DBを読み、基本的な絞り込みをSQLへ渡します。SPARQLの結合はRDFLibが評価し、全件エクスポートは元表全体を走査する場合があります。[詳細](VIRTUAL_GRAPH.md)。

## 検証と推論

- **SHACL**(`[shacl]`): 本物の形状制約(カーディナリティ・値域)を
  `urn:trikedb:` 名前空間に対して。`trikedb validate` はCIでそのまま使える

  文字列のノード `type` は、従来の `t:type "Employee"` プロパティと
  `rdf:type t:Employee` の両方に投影される。標準の `sh:targetClass` と
  `sh:class` で型付きノードを対象にできる。従来のSPARQLクエリや
  `sh:targetSubjectsOf` も `t:type` を引き続き使える。検証は明示的に
  呼び出したときだけ実行される。

  ```turtle
  t:EmployeeShape a sh:NodeShape ;
    sh:targetClass t:Employee ;
    sh:property [ sh:path t:employeeId ; sh:minCount 1 ] .
  ```
- **OWL-RL**(`[owl]`): 述語に特性を宣言して、導かれる事実を実体化。
  推論は**魔法ではなく実体化** — 導出された事実は `inferred: true` タグ付きで
  YAMLに書かれ、diffでレビューできる。その場限りの推移閉包なら
  SPARQLのプロパティパス(`t:INHERITS+`)でOWL不要

## 標準RDFとの受け渡し

編集用の正本は引き続きYAMLで、HTMLワークベンチの動作は変わりません。
標準RDFのTurtle（`.ttl`）、N-Triples（`.nt`）、JSON-LD（`.jsonld`）を
取り込み、TurtleとJSON-LDを書き出せます。往復で保証するのは**RDFグラフの同型性**です。
IRI、空白ノード、データ型付き・言語タグ付きリテラルは保持します。
空白ノードのラベルやトリプルの順序は同一性の対象ではありません。

```bash
trikedb import graph.yaml source.ttl --shapes shapes.ttl --base https://example.org/kg/
trikedb turtle graph.yaml --base https://example.org/kg/ > graph.ttl
trikedb jsonld graph.yaml --base https://example.org/kg/ > graph.jsonld
trikedb r2rml-turtle graph.yaml product-catalog-mapping > mapping.ttl
trikedb validate graph.yaml shapes.ttl --base https://example.org/kg/
```

持ち出し口は役割ごとに分かれます。`turtle` は定義済みグラフ、
`r2rml-turtle` はリレーショナルデータへのマッピング、
`agent_workflow(action="export_rdf", run_id=...)` は一つの実行履歴を出力します。
R2RMLでは行データは元DBに残ります。RDF出力だけでは、接続資格情報、製品固有の権限、
実行可能なアクション処理、サービス固有ポリシーは移りません。移行先に合わせた接続・実行アダプターが必要です。

独自名には安定したbase IRIを一つ決め、エクスポート・SPARQL・SHACLで
同じ値を使ってください。既定値の`urn:trikedb:`は互換性のために残ります。
取り込んだ絶対IRIは`rdf_terms`で保持します。文字列のノード`type`は
`t:type`と`rdf:type`の両方に、ノードプロパティはRDFリテラルに、
属性付き関係はRDFのreificationに変換します。`--shapes`は保存前に
候補全体を検証し、`[shacl]`追加機能が必要です。JSON-LDの外部`@context`は
暗黙のネットワークアクセスを防ぐため取り込み時に拒否します。

RDFからの再取り込みはTrikeDBの編集用構造を復元しません。オントロジー宣言、
編集可能なノードプロパティ、関係の属性は通常のRDF事実として入ります。
編集・レビューにはYAMLを保持してください。名前付きRDFグラフは対象外です。

## YAMLは必ず手で書くのか

書かなくていい。YAMLは**保存形式**であって編集インターフェースではない。
人がdiffを読めるように選んだ「書き下し方」であって、それをタイプすることを
要求する仕組みはどこにもない。以下の書き込み経路はすべて同じコアを通り、
同じオントロジー検査を受け、同じ文書を生む:

| 書き込み経路 | 使う場面 |
|---|---|
| `db.add(s, p, o, **attrs)` | Python — スクリプト・ノートブック・ETL |
| `trikedb add FILE S P O -a k=v` | シェルやMakefileから1件 |
| `trikedb import FILE data.csv` | 表計算・TSV・Markdown表に既に事実がある |
| `db.sparql("INSERT DATA {...}")` | SPARQLで考えている / トリプルストアからの移行 |
| MCP の `add_triple` / `set_node` | エージェントが書く — 一番多いケース |
| `db.infer(apply=True)` | 既に導かれている事実をOWL-RLに実体化させる |
| YAMLを直接編集 | 小さいグラフのレビューや修正。テキストエディタも正当なクライアント |

オントロジーガードはこの全経路に等しくかかる。だから「エージェントが書いた」
と「人が書いた」で語彙がズレることが起きない。検査を後追いのlinterではなく
**書き込み境界**に置いているのはそのためである。

### ブラウザーで編集する

グラフの閲覧とYAMLのレビュー編集を試す場合は、
[`examples/review_app/`](../examples/review_app/)を参照してください。変更を下書きに保ち、
YAMLとMarkdownの差分を確認してから、必要に応じてプルリクエストを作成できます。
これはライブラリ組み込みの書き込みAPIではなく、使い方を示すサンプルアプリです。

## HTMLワークベンチはどこに出るのか

ワークベンチはグラフの**描画結果**であって、グラフの一部ではない。
グラフがどこにあるかがページの出力先を決めることはない:

```bash
trike ui generate graph.yaml                          # -> graph.html（隣に出る）
trike ui generate s3://bucket/kg/graph.yaml           # -> カレントに graph.html
trike ui generate graph.yaml -o docs/index.html       # 明示指定
trike ui generate graph.yaml -o s3://site/kg.html     # バケットに公開
```

リモートグラフはデフォルトでカレントディレクトリに、グラフ名で出る。
URLには「隣に置く」相手のファイルが存在しないため。`-o` はローカルパスと
オブジェクトURLを受け付けるが、**ウェアハウスURLは受け付けない** — あの行は
グラフを保持しているので、ページを書き込むとローダーが読めないマークアップで
グラフを上書きしてしまう。

ページはCDN依存の単一ファイル（1ファイル・ビルド不要・サーバ不要）なので、「公開」は
どこかに置くだけでよい。GitHub Pages用にコミットする、バケットに置く、
チケットに添付する。`trikedb check --html PATH_OR_URL` はページに埋め込まれた
コンテンツハッシュとグラフを照合し、古ければ失敗する。生成物をバージョン管理に
置いても安全なのはこれがあるから。

## 育つグラフを健全に保つ

```mermaid
flowchart LR
    E("書き込み<br/>エージェント · CLI · API · import") --> G("trike ui generate<br/>ビュー再生成")
    G --> C("trikedb check<br/>パース+鮮度")
    C --> A("trikedb audit<br/>重複 · 名前衝突 · 孤児")
    A -->|クリーン| PR("commit / PR — またはグラフ自身の履歴")
    A -->|"所見あり (--json)"| LLM("レポートをエージェントに渡す<br/>マージ案をPRとして提案させる")
```

`audit` の所見: `duplicate-triple` と `link-contradicts-declaration` は
エラー(終了コード1)、`name-collision`・`similar-facts`・`orphan-node`・
`unused-predicate`・`unchecked-link`・`event-written-on-node` は警告。イベントは丸ごと比較される:
時刻・実行者・残した状態まで全部一致して初めて重複。別の日に同じ文面で
書かれた2つも、同じ瞬間に入って別のことをした2つも、二度書かれた1つの
事実ではなく「起きた2つのこと」 — それはログが仕事をしているだけだから。

`audit` は意図的に決定論。ヒューリスティクスを超える意味的な重複整理は
エージェントの仕事で、エージェントが何を書こうとオントロジーガードが
語彙の内側に留める。

**レビュー工程の形は「グラフがどこにあるか」で変わる。** バックエンドを選ぶ
前に決めておく価値がある:

- **gitの中のファイル** — 元々の物語であり、今も一番強い。変更はすべて
  レビュー可能なdiffになり、`audit` と `check` はCIで回り、履歴とblameが
  無料で付く。レビューできる規模で書き手が少ないなら常にこれ。
- **オブジェクトストレージ／ウェアハウスのグラフ** — プルリクエストは無い。
  書き込みは即座に反映されるので、レビューは別の場所へ移す必要がある。
  すなわち書き込み境界のオントロジーガード（これが存在する理由がまさにこれ）、
  変更ごとではなく定期実行の `audit`、そしてバックエンド自身の履歴 —
  S3のオブジェクトバージョン、ウェアハウスのtime travelと `updated_at` 列。
  エージェントが共有グラフを編集するのは、まさにこの形のためのもの。
- **意図的に両方** — レビュー済みのグラフをgitに置き、エージェントには別の
  共有グラフを書かせ、workspaceファイルで2つをunionするチームもある。
  キュレーションと蓄積が分離され、どちらも相手を待たない。

どれを選んでもループの形は同じ: 書く → ビュー再生成 → check → audit →
所見に対処する。動くのは最後のゲートだけ。

## Extras

| Extra | 追加されるもの | 依存 |
|---|---|---|
| *(コア)* | 上記すべて(↓以外) | PyYAML, rdflib, pyoxigraph |
| `[mcp]` | `trikedb mcp`(stdio) | mcp >=1.30,<2 |
| `[serve]` | `trikedb serve` | mcp, uvicorn, starlette |
| `[oauth]` | `trikedb serve --oauth-issuer` | mcp, pyjwt[crypto] |
| `[remote]` | `s3://` 等 | fsspec, s3fs; add gcsfs for gs:// |
| `[snowflake]` | R2RML仮想読取用コネクタ | snowflake-connector-python |
| `[bigquery]` | R2RML仮想読取用コネクタ | google-cloud-bigquery |
| `[shacl]` | `validate` | pyshacl |
| `[owl]` | `declare` / `infer` | owlrl |
| `[semantic]` | `search`(埋め込み・多言語・torch不要) | model2vec, numpy — **初回に約1GB取得**、上の「埋め込みモデル」 |
| `[networkx]` | `to_networkx`(プロパティグラフ投影) | networkx |
| `[oxigraph]` | 何も追加しない（pyoxigraphはコア依存） | pyoxigraph |

## RDF termの表現

`rdf_terms` は予約済みの triple フィールド(および `add` のキーワード)で、edge属性ではありません。`s`/`p`/`o` を `kind` 付きの spec にマップします — `iri`・`bnode`・`literal`。literalになれるのは目的語だけで、述語は必ずIRIです。任意の `value` で完全な字句RDF値を指定でき、省略時はs/p/oの文字列を使います。literal specには `language` か絶対 `datatype` のどちらか一方を指定でき、両方は不可。literalは空でも構いません。`value` なしの明示IRIは通常のbase/名前エスケープを使います。型メタデータは、字句上は同一になるtripleを区別します。

```python
db.add("a", "P", "New York", rdf_terms={"o": {"kind": "iri"}})
db.add("a", "P", "hello", rdf_terms={"o": {"kind": "literal", "language": "en"}})
db.update('INSERT DATA {t:a t:P "42"^^<http://www.w3.org/2001/XMLSchema#integer>}')
```

NetworkXのedge keyは通常は述語を使い、そうでなければ衝突するRDF項には別々のtuple keyが割り当てられます。ユーザーの `label` は表示ラベルを上書きし、ユーザーの `key` は属性として残ります。NetworkXとパターンクエリは端点を字句文字列で同定するので、文字列が同じIRIとliteralは別々の属性グラフノードにはなりません。RDF出力はその区別を保ちます。
