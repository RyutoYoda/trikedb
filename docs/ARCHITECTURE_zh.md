<b>简体中文</b> · [English](ARCHITECTURE.md) · [日本語](ARCHITECTURE_jp.md) · [简体中文](ARCHITECTURE_zh.md)

# 架构

一个可编辑图对应一份YAML或JSON文档。存储层负责字节与版本令牌，核心负责事实与元数据，适配器提供Python、CLI、MCP和HTTP。R2RML虚拟图是独立的只读路径，可将关系数据库中的现有行作为RDF读取，不会复制到YAML文档中。这是小型嵌入式图库，不是事务型RDF dataset服务器。

```mermaid
flowchart TB
    LA["<b>层1</b><br/>接口 — 写入"]
    LG[" "]
    LB["<b>层2</b><br/>核心 — 恰好一个"]
    LC["<b>层3</b><br/>存储 — 任选一个"]
    LD["<b>层4</b><br/>投影 — 从不存储"]
    LE["<b>层1</b><br/>接口 — 读取"]
    LA ~~~ LG ~~~ LB ~~~ LC ~~~ LD ~~~ LE

    WA("agent<br/>MCP")
    WC("应用<br/>REST · Python")
    WI("批量导入<br/>CSV · Markdown · YAML<br/>Turtle · N-Triples · JSON-LD<br/>可选的SHACL验证后保存")
    WP("程序<br/>SPARQL UPDATE")
    G{{"声明与写入守卫<br/>词汇 · domain → range · requires · by<br/>类型变化重新检查边 · batch原子地完成"}}
    C("<b>一份文档</b><br/>triples · nodes · 谓词声明 · workflows · R2RML mappings")
    subgraph pick["一个图只存在于其中一个 — 绝不同时存在"]
        direction LR
        SF("文件<br/>graph.yaml · graph.json")
        SO("对象<br/>s3:// · gs:// · az://")
    end
    RT("现有SQL表<br/>SQLite · Snowflake · BigQuery · Databricks")
    RM("R2RML映射<br/>TrikeDB YAML或Turtle · 只读DB-API")
    RV("虚拟RDF图<br/>SPARQL · RDF导出")
    PO("oxigraph<br/>SPARQL SELECT · ASK")
    PR("rdflib.Graph<br/>更新 · owlrl · pyshacl<br/>导出Turtle · JSON-LD")
    PN("networkx<br/>图算法")
    PD("没有引擎<br/>页面内的文档")
    subgraph query["<b>查询与检索</b> — 派生视图 · 从不存储"]
        direction TB
        QAPI["用户API<br/>sparql · query/match · find · search"]
        QENG["内部引擎<br/>Oxigraph: SPARQL SELECT / ASK<br/>rdflib: 更新 · CONSTRUCT · OWL / SHACL<br/>延迟embedding: 查询时 · 按句缓存"]
        QAPI --> QENG
    end
    RQ("agent MCP · CLI · REST · Python · HTML<br/>所有读取图的入口")
    RG("程序<br/>Python")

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

按从上到下阅读：核心是一份文档，存储是选定的一个目的地，投影是按需生成的
视图，而不是额外副本。实线表示文档移动或持久化，虚线表示按需生成。守卫保护
受支持的 API 写入；手工编辑的文件默认可用于修复，`audit`和可选严格加载会拒绝错误。

R2RML路径与文档存储选择无关。常用YAML映射定义在`ontology.mappings`下，并以`r2rml_mapping`节点ID为键；
它是映射配置，不会变成RDF节点属性或普通三元组。打开虚拟图时，TrikeDB会在内存中将其编译为标准R2RML RDF，
然后通过调用方传入的DB-API连接读取源表，并通过Python提供虚拟RDF图。仍支持Turtle映射。
当前没有通用SPARQL-to-SQL优化器，也不会通过现有MCP和HTML适配器读取虚拟行。详情见[虚拟图映射规范](VIRTUAL_GRAPH.md)。

原生YAML中的工作流表示仍以三元组和节点元数据保存在同一份文档中。
R2RML映射定义也可以放在同一份YAML中，但它是与普通RDF投影分开的配置。
RDF文件是交换格式，而不是另一层存储。导入时如果指定SHACL shapes，
会先在内存中验证变更，仅在验证成功后保存。

## Agent 工作流与共享 Markdown 指南

工作流定义和 Markdown 指南仍作为可审阅文件管理。`scope: global` playbook 在工作流选择前传递，
关联到工作流的 playbook 则在 `start` 后传递。Workflow API 通过同一调用者的任务上下文约束选择和启动，
运行记录保存内容摘要而非 Markdown 正文。可以审计是否传递，但不能证明 agent 阅读或遵守了文本。

```mermaid
flowchart LR
    Y["图谱 YAML<br/>global playbook + workflow 三元组"]
    M["本地 Markdown<br/>global / workflow playbook"]
    B["可选 Worker bundle<br/>嵌入图谱与关联 Markdown"]
    T["运行环境<br/>标准 MCP 或 Cloudflare Worker"]
    P["prepare_task(query)<br/>传递共享 Markdown"]
    A["Agent<br/>明确选择工作流"]
    R["recommend / select / list<br/>同一 task_id"]
    S["start(workflow_id, task_id)<br/>校验候选与定义"]
    L["运行记录<br/>SQLite 或 Worker D1<br/>ID、摘要、状态，不含提示/正文"]
    X["execute_step<br/>仅在可信宿主执行器可用时"]
    Y --> T
    M --> T
    Y --> B --> T
    M --> B
    T --> P --> A --> R --> S --> L
    S --> X
    R -. "选择候选" .-> A
```

Worker 只打包声明的 Markdown 资源：global playbook、工作流关联的 playbook 和工作流关联的本地 skill，
并将任务上下文和运行状态保存到 D1。
它不会获取远程 skill，也不会执行外部 MCP 工具。参见[Worker 架构](../mcp/cloudflare-worker/README.md)。

## 数据与投影

Triple保存s/p/o、边属性和可选rdf_terms。旧文档保留原映射：名称变为urn:trikedb:下的IRI（http/https/urn保持绝对值），含空白的object为literal。显式RDF term保留IRI、blank node、literal的datatype/language。含空格实体应显式声明IRI object。

_statements()定义RDF投影，供rdflib和Oxigraph使用；Turtle和JSON-LD输出同一投影。节点属性是literal，字符串`type`还会投影为`rdf:type`，供标准类目标使用。边属性挂在生成的blank-node statement上。UPDATE WHERE能读取合成元数据，但SPARQL不能删除它们。NetworkX从文档构建词法property graph，但不是无损的RDF dataset。

## 更新与失败

非空ontology在add、import、SPARQL INSERT时检查谓词；HTTP(S)绝对谓词是RDF/OWL词汇的例外。普通加载允许修复手工编辑的文件；`audit()`将未声明谓词报告为错误，`validate_on_load=True`在打开和重载时拒绝所有audit错误。SHACL验证独立进行。reload从存储文档重建ontology。

API返回的Triple和属性是独立副本。通过API修改以使缓存失效；直接修改nodes_meta、ontology或内部字段不提供缓存一致性。batch在其主体或最终save失败时回滚事实、属性及ontology，也支持嵌套。它不是分布式事务，内部显式save及外部副作用不能撤销。

## 持久化与并发

本地save先在用户缓存中的每文件锁下比较内容哈希，再写入同目录临时文件并fsync、replace。保留已有权限和symlink目标，新文件权限0600。replace前失败保留旧内容。同一主机、同一用户的TrikeDB进程可以协调，但忽略该锁的外部程序若同时写入仍可能竞态。不保证目录fsync级断电耐久性。

S3使用条件单次PUT（ETag/If-Match或不存在时创建）。write返回自身提交token，保存后不通过HEAD误用其他writer的token。S3条件multipart不支持，其他fsspec后端无CAS保证。

同一serve进程中的REST/MCP共享TrikeDB并在可重入锁下串行操作。每次请求前检查本地文件内容哈希并重载外部编辑。MCP遇到条件保存冲突后reload并重放操作。不同进程不共享内存；Python调用者须自行同步，并在冲突后reload。read_only保护公开API，不限制任意Python内存操作。

## 模块与分层

`model` 定义事实本身。`rules` / `rdf` / `reasoning` 说明文档的含义，`storage` / `persistence` 负责读写，`audit` 读取成品文档，`merge` 说明一批将要写入的三元组会对它做什么。`db` 是它们合起来的那个存储——它的方法都在向这些模块委派，而模块把存储当第一个参数收下，不会反过来 import `db`。`html` / `importers` / `extract` / `embeddings` 放在核心**之上**：图谱不该依赖画它的那张页面，不该依赖它可以从哪些文件格式构建，不该依赖一个抽取器，也不该依赖一个未必装了的嵌入模型。`prompts` 和 `templates` 一起放在最底层——提示词是数据，所以抽取精度的改动会以一份人能读的 diff 送达。`cli` / `mcp_server` / `serve` 是最上层的入口。

import 只能从高层指向严格更低的层，单向。函数内部的 import 是让可选适配器保持可选的手段，因此不算依赖——`db.to_html()` 在被调用时才 import `html`，`db.extract()` 才 import `extract`。另有一个回归测试会解析 `extract.py`，一旦它 import 了标准库和 trikedb 自身以外的东西就失败：不捆绑模型厂商正是这里的功能，而一个没人检查的保证，只能算是保证到有人加一行 import 为止。`tests/test_architecture.py` 声明了这些层，代码一旦对不上就让构建失败，包括新增模块却没有给它定层的情况。**声明出来，并且强制执行**——这正是这个库对本体所主张的那件事，用在了仓库自己身上。

## 查询与边界

SELECT/ASK通常由Oxigraph执行；CONSTRUCT/DESCRIBE、fallback、更新、OWL/SHACL由rdflib执行。pattern query使用核心匹配代码。存在PREFIX或注释的模糊SPARQL开头通过解析器分派。

`search()`是语义检索投影：它把当前triple和节点属性转换为句子，只有查询时才延迟生成embedding，并把向量作为图文档之外、可替换的逐句缓存保存。`find()`把宽泛的语义召回与精确的结构过滤组合起来；两者都不会修改已存储的事实。

更新支持单一default graph的INSERT/DELETE及CLEAR/DROP DEFAULT。named graph、WITH/USING、LOAD/CREATE/COPY/MOVE/ADD在持久化前拒绝。合成元数据通过属性API修改。SPARQL返回词法字符串，不是完整的带类型results protocol；类型信息请使用to_rdflib/to_jsonld。

API更新使查询缓存失效。语义搜索按句缓存embedding，只重新编码变化内容。保存仍重写整个文档。历史速度图描述当时的版本和硬件，不保证当前性能。

## HTML与验证

工作台可作为一个HTML文件分发。默认从CDN加载vis-network和Oxigraph WASM；`offline=True` 嵌入固定版本的JS/WASM及许可证声明，可在无网络时从 `file://` 使用。图数据使用script-safe JSON及按上下文转义的DOM输出。内部绘图ID为数值，显示保留原名称，避免特殊名冲突。非有限数值显示为文字。

tests/test_review_regressions.py覆盖审计问题及RDF/存储边界；tests/browser_smoke.py在新浏览器中测试正常和恶意数据。发布前验证也测试sdist及依赖下限。fake storage测试说明协议行为，不证明云服务耐久性。参见[API](REFERENCE.md)与[测量限制](../benchmarks/README_zh.md)。

### 写入守卫接受和拒绝什么

守卫不是让LLM阅读自然语言、猜测事实是否“听起来合理”，而是基于声明的写入检查。
声明可以只是描述（允许的词汇），也可以带有`domain`、`range`、`requires`和`by`
（强制约束）。事实与声明位于同一份文档和diff中。

```yaml
ontology:
  predicates:
    SHIPPED_FROM: {domain: order, range: warehouse}
    DELIVERED_TO:
      domain: order
      range: region
      requires: SHIPPED_FROM
      by: courier
  nodes: {}
  triples: []
```

```python
db.add("ORD-1", "SHIPPED_FROM", "WH-1")       # 类型匹配则接受
db.add("ORD-1", "DELIVERED_TO", "Tokyo",       # 没有by：拒绝
       at="2026-09-14")
db.act("ORD-1", "DELIVERED_TO", "Tokyo",        # 已发货后接受
       by="Courier-7", at="2026-09-14")
db.add("ORD-1", "DELIVER_TO", "Tokyo")          # 未声明名称：拒绝
```

未声明的谓词在落地前拒绝。端点类型已知时，方向错误或不兼容的边也拒绝：声明为
`order -> warehouse`的关系不能反写为`warehouse -> order`。`by`要求执行者并检查其
已知类型；`requires`要求时间，并要求action任一端点上存在更早的前置事实。像
`?order PLACED_BY ?s`与`?order CONTAINS ?o`这样的多步条件会进行精确匹配。格式错误
的`requires`在声明时拒绝，不会拖到运行时变成无法满足的规则。

import使用同一个`add()`路径。在`batch()`或批量导入期间，可能稍后到达证据的前置条件
会暂存，并在batch结束时重新检查；仍失败时整个batch回滚。`set_node()`稍后添加类型时
也会重新检查已有的边。类型未知时不靠猜测判为无效，而由`audit()`报告未解决的情况。

边界是有意设计的：API的`add`、`act`、import及受支持的SPARQL insert执行适用的检查。
普通加载只检查形状和语法以便修复；audit报告未声明谓词，严格加载拒绝audit错误。

### 守卫在代码中实际做什么

关键路径不是特殊的AI，而是普通的Python代码。来自受支持API的写入会按以下顺序
检查：

```python
self._check_predicate(p)          # 关系名称是否已声明
self._check_link(s, p, o)         # 两端类型和方向是否匹配
self._check_action(triple)        # 时间、前置条件、执行者是否有效
```

第一步检查关系名称是否在声明列表中。第二步读取声明的`domain`（关系起点允许的
类型）和`range`（关系终点允许的类型），并与两个端点节点的类型比较。第三步检查
`by`、`requires`和时间。检查失败会抛出`OntologyError`，在新事实保存之前停止。

检查前置条件不调用LLM。TrikeDB维护按“关系名称＋端点”建立的搜索索引，寻找所需的
历史事实并比较时间。如果前置条件有多步，就连接固定长度的`(主语・关系・宾语)`模式
进行匹配。在batch中，可能因后续输入而改变结果的条件会暂存，并在最后重新检查；
仍然失败时，整个batch恢复到原来的状态。

`rdflib`和`Oxigraph`并不在后台替它做这个判断。它们负责执行RDF/SPARQL查询和相关
投影；写入守卫本身位于`rules.py`。
