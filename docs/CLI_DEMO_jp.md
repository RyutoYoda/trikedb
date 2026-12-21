# CLIからTrikeDBを試す

[スターターグラフのデモ](https://ryutoyoda.github.io/trikedb/cli-starter-demo.html)は、以下のコマンドで作る小さなグラフを表示しています。Colabとは別のデモです。コマンドを順に実行して、初期化、事実の追加、検索、ブラウザー表示を試せます。

デモ用のディレクトリを作って移動し、`uv`プロジェクトを作ってTrikeDBを追加します。ここで作られるプロジェクト内の`.venv`を、後のMCP登録で使います。

```bash
mkdir trikedb-sandbox
cd trikedb-sandbox
uv init
uv add 'trikedb[mcp]'
```

スターターグラフを作り、事実を1つ追加して検索します。

```bash
uv run trikedb init
uv run trikedb add graph.yaml sample-vendor PROVIDES sample-job
uv run trikedb query graph.yaml -w '?vendor PROVIDES ?job'
uv run trikedb stats graph.yaml
```

エージェントに登録する前に、グラフが読み込まれたことを確認します。スターターグラフでは、7 triplesと2件の`PROVIDES`が表示されます。

```bash
uv run trikedb stats graph.yaml
```

ブラウザーでグラフを開きます。

```bash
uv run trikedb ui graph.yaml
```

## エージェントからグラフを使う

MCPクライアントがサーバープロセスを起動します。`trikedb mcp graph.yaml`を単独でターミナルから実行しないでください。MCPクライアントが標準入力からJSON-RPCを送らないため、空行や入力終了でプロトコルエラーになります。既存グラフでは、`init`をやり直さず、クライアントにコマンドを登録します。

既存のMCP設定を消さずに片付けられるよう、デモ専用の名前を使います。すでに `trikedb` というMCP設定がある場合は、それを削除しないでください。

### Codex CLI

プロジェクトディレクトリから登録します。

```bash
# 上でuvが作ったプロジェクト内の.venvとgraph.yamlを使います。
codex mcp add trikedb-cli-demo -- "$(pwd)/.venv/bin/trikedb" mcp "$(pwd)/graph.yaml"
codex mcp list
```

CodexはユーザーのMCP設定に登録します。プロジェクトディレクトリでCodex CLIを起動または再起動し、`/mcp` を単独で実行して接続状態とツール一覧を確認します。すでに `trikedb` が接続済みなら新たに登録する必要はありません。

### Claude Code

プロジェクトディレクトリから登録します。

```bash
claude mcp add --scope project trikedb-cli-demo -- "$(pwd)/.venv/bin/trikedb" mcp "$(pwd)/graph.yaml"
claude mcp list
```

Claude Codeをプロジェクトディレクトリで起動または再起動します。プロジェクトMCPの確認を求められたら承認してください。`/mcp` は単独で実行して接続を確認し、その後に次の質問を通常メッセージとして送ります。

### 質問する

Codexでは、`/mcp` に続けて質問を入力せず、接続確認のあとに質問文だけを送ります。`/mcp trikedb` を質問の先頭に付ける必要もありません。`@`の候補一覧もMCPサーバーを選ぶものではなく、ファイル、フォルダー、プラグイン、スキル、タスクなどへのメンションです。次の質問をそのまま送ります。

> TrikeDB MCPを使って `graph.yaml` を検索して。`PROVIDES` でつながるvendorとjobをすべて挙げ、それぞれのjobに `INGESTS_TO` の書き込み先tableが記録されているか答えて。グラフにない関係は推測しないで。

期待する結果は、`salesflow-crm` が `crm-sync-job` を提供し、そのjobは `RAW_CRM_CONTACTS` に取り込むこと、`sample-vendor` が `sample-job` を提供する一方で、そのjobには `INGESTS_TO` の記録がないことです。

### 片付ける

エージェントのセッションを終了してから、デモ用のMCP登録だけを削除します。

```bash
codex mcp remove trikedb-cli-demo
```

Claude Codeの場合はこちらです。

```bash
claude mcp remove trikedb-cli-demo --scope project
```

デモで追加した関係だけをグラフから削除する場合は、次を実行します。

```bash
uv run trikedb rm graph.yaml -s sample-vendor -p PROVIDES -o sample-job
```

使い捨てのプロジェクトディレクトリを作った場合は、不要になってからそのディレクトリを削除できます。今後も使う場合は `graph.yaml` と環境を残してください。

公開デモの元になったYAMLは [`examples/cli-starter-demo.yaml`](../examples/cli-starter-demo.yaml) です。
