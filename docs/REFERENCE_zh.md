<b>简体中文</b> · [English](REFERENCE.md) · [日本語](REFERENCE_jp.md) · [简体中文](REFERENCE_zh.md)

# trikedb 参考手册

每一个功能，以及怎么用。设计理由见
[ARCHITECTURE_zh.md](ARCHITECTURE_zh.md)；基准测试方法见
[benchmarks/](../benchmarks/)。


**兼容性与安全性约定。** 这里只有一个默认图：SPARQL 读取，加上对默认图的 INSERT/DELETE 与 CLEAR/DROP；命名图与 dataset 级更新会被拒绝。历史数据中含空白字符的宾语按字面量处理；要表示 `New York` 这样的实体，请用 `rdf_terms={"o": {"kind": "iri"}}`。经 SPARQL 插入的 RDF 类型、语言标签和空白节点现在能在保存/重载后保留。RDF/JSON-LD 导出保留完整的 RDF 投影（含元数据）；pattern/NetworkX/SQL 视图使用词法名称。

API 返回的三元组与属性都是快照；请用变更 API，不要直接改返回的对象。`batch()` 在函数体失败或最终保存失败时回滚它的内存状态；块内显式保存过的内容和产生的外部副作用无法撤销。`reload()` 使用已存储的本体。白名单在配置后作用于 API 插入（HTTP(S) 述语除外）。手工编辑的文件默认可打开以便修复；`audit` 将未声明谓词报告为错误，`validate_on_load=True` 会在打开和重载时拒绝所有 audit 错误。SHACL 另行验证。

本地保存先在每文件锁下比较内容哈希，再原子替换；旧版本保存会抛出 `ConcurrentWriteError`。MCP/REST 在每次请求前重载被其他写入者修改的本地文件。Python 调用者遇到冲突后使用 `reload()`。S3/SQL 条件保存使用自身 commit 返回的令牌，其他 fsspec 后端没有这个保证。HTML 默认使用 vis-network/Oxigraph CDN；`offline=True` 会嵌入固定版本的资源以供离线打开。详见 [API 约定](https://github.com/RyutoYoda/trikedb/blob/main/docs/REFERENCE.md)。


**下文中的性能数字，是在各自记录的硬件与版本上历史测得的结果，不是本次发布重新测量的保证值。**

## 全局图景

```mermaid
flowchart LR
    subgraph ingest["写入 — 每条路径都受本体守卫"]
        direction TB
        I1("CSV / TSV / Markdown 表格<br/>trikedb import")
        I2("经 MCP 的智能体<br/>add_triple · set_node")
        I3("CLI add / Python API")
        I4("SPARQL INSERT / DELETE")
        I5("OWL 推理<br/>物化为 inferred: true")
    end

    subgraph store["存储"]
        Y[("graph.yaml<br/>本地 · s3:// · workspace union")]
        H("健康检查: check · audit · SHACL")
    end

    subgraph serve["对外"]
        direction TB
        S1("SPARQL 1.1 / 模式查询")
        S2("MCP — stdio 或 Streamable HTTP")
        S3("HTML 工作台 / GitHub Pages")
        S4("REST: POST /sparql")
    end

    C("AI 智能体 (MCP)<br/>应用 (REST)<br/>人 (Web UI)")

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

## 文件格式

一个 YAML 文件就是数据库。`ontology` 是图文档的根节点，谓词、节点、三元组和可选
的工作流简写都在其中定义。引用的节点和谓词都要在同一图文档中声明；即使是空图，
也应提供空的 `predicates`、`nodes` 和 `triples`：

```yaml
ontology:
  predicates:
    PROVIDES: "SaaS 厂商 -> 采集任务"   # 说明只是文档
    # 形状会被强制：写在错误节点类型之间的边，
    # 在进来的那一刻就被拒绝，而不是先存下来事后再报告
    INGESTS_TO: {description: "任务 -> 表", domain: job, range: table}
  nodes:
    salesflow-crm: {type: saas, label: SalesFlow, url: "https://...", plan: enterprise}
    crm-sync-job: {type: job, label: CRM sync job}
    RAW_CRM_CONTACTS: {type: table, label: Raw CRM contacts}
  triples:
    - {s: salesflow-crm, p: PROVIDES, o: crm-sync-job}        # 紧凑写法
    - s: crm-sync-job                                          # 多出来的键
      p: INGESTS_TO                                            # 都会变成
      o: RAW_CRM_CONTACTS                                      # 边属性
      schedule: hourly
      prov: "design_doc.md"
```

值得采用的约定：`prov:`（这条事实从哪来）、`deprecated: true`（渲染成虚线），
以及把变更事件写在**被它改变的那个节点**上 —— 一条以该节点为主语的
`AFFECTED_BY` 三元组，带上 `at:`（何时）、`by:`（谁）和 `state:`（留下了
什么状态）。

这些要用 `act()` 写，而不是 `add()`：它在一次写入里打上时间戳、追加事件，
并把节点移到这次动作留下的状态。事件的身份包含它的时间，所以同一个动作跑
两次就留下两条记录 —— 往日志里追加，永远不会把日志覆盖掉。

述语声明可以是一段说明（注释而已，没有任何东西会校验它），也可以是一个形状
（`domain` = 允许出现在主语位置的节点类型，`range` = 允许出现在宾语位置的
类型）。形状由每一条写入路径强制执行：`add`、`act`、SPARQL `INSERT`、MCP
工具和 CLI。检查只在端点类型已知的地方运行 —— 类型写在用到它的边之后，
和写在之前一样常见 —— 而 `set_node` 会从节点这一侧运行同样的检查，所以
两者谁先写并不能决定这张图是否遵守自己的本体。任何写入路径都还没能检查的，
由 `audit` 报成 `unchecked-link`；而从别的途径混进来的矛盾（手工编辑过的
文件、事后补上的声明）则是一条 error 级别的发现。

形状说的是一个动作可以连接什么。另外两个键说的是**什么时候才可以执行**和
**谁才可以执行** —— 这是类型检查够不着的另一半：发货之前就送达的订单不违反
任何类型，没有人批准过的调价在类型上完全正确：

```yaml
ontology:
  predicates:
    SHIPPED_FROM: {description: "order -> depot", domain: order, range: depot}
    DELIVERED_TO:
      description: "order -> where it was handed over"
      domain: order
      range: region
      requires: SHIPPED_FROM     # 这件事必须先发生过
      by: courier                # 而这是有权执行它的人
  nodes: {}
  triples: []
```

`requires` 指向一个述语：在不晚于当前这个动作的时刻，它必须已经对该动作
**触及**的某样东西发生过；写成列表就表示全都要满足 —— 字面意思。是
**触及**而不是"作为主语"，因为 promotion 会把一个动作所关于的东西从边的
一端挪到另一端，而且两个方向都会挪：

- *被要求的那个事件*被 promote —— 一次带原因和批准人的下架写成
  `RET-0007 RETIRED "Copper Kettle"`，水壶自己身上并没有 `RETIRED`；
- *动作本身*被 promote —— `MIT-0007 MITIGATED INC-2025-01` 让缓解措施
  成为自己的主语，而刚刚创建出来的缓解措施没有历史可问。那个必须先被提出
  的故障，在边的另一端。

所以两条边的两端都会被读，就像 `history()` 读一个节点那样。把任何一边限制
成只看主语，都会让前提条件恰好在 promotion 存在的理由那种情形下失效。不带
时间的动作会被直接拒绝：否则"在……之前"就是一个没有东西能回答的问题。

前提条件可以跨成员图。演示里 `SHIPPED_FROM` 被声明为要求 `PLACED_BY`，
而这两者在不同的文件中 —— 一个订单的完整故事只在 union 里才是完整的，
而 `audit` 读的正是那个 union。

`by` 指的是执行者的节点类型，会与 `by=` 属性核对。一旦声明，执行者就成了
必填项 —— 没有人签署的动作，是审计轨迹上一个类型完全正确的窟窿。

### 跨多个步骤的条件

一条边往往不足以说明什么让一个动作合法。"只有买过这件东西的人才能写评价"
是 `PLACED_BY` 与 `CONTAINS` 的连接，而夹在中间的订单，评价的两端都没有提
到它，所以任何单边检查都够不着。把步骤写成 `(s p o)` 模式而不是一个名字，
它们就会按共享变量连接起来 —— `?s` 和 `?o` 代表动作自身的两端：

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

记得加引号：在 YAML 的 flow 写法里，开头的 `?` 是显式键标记。一条
`requires` 条目要么一个词，要么三个词；其他形式会在读取声明时就被拒绝，
而不是被当成一个永远匹配不上任何东西的述语名留下来。

时钟对每一个步骤都生效，而不带日期的步骤 —— 这里的 `CONTAINS` —— 只是
"已经为真"，而不是"那天发生的事"。条件不满足时，消息会指名**哪一个步骤**
是空的，以及它是"到那时为止是空的"还是"根本就是空的"：一个三步条件只有说
清楚在哪里断掉，才谈得上可调试：

```
REVIEWED is declared to require (?order PLACED_BY ?s; ?order CONTAINS ?o)
first, but for (TC-1008 REVIEWED Cast Iron Skillet 26cm) nothing
satisfies (?order CONTAINS ?o) at all
```

那个顾客是真的，那件商品是真的，两边的类型都对，日期也说得通。类型检查
会放它过去，条件不会。

### 当答案还没有定下来的时候

`requires` 是**单调的**：多写三元组只可能让一个条件被满足，不可能让它被
破坏。所以在一张还没建完的图上不满足的条件，是"还没写下来的证据"，而不是
违规 —— 关于"拒绝它"这件事，唯一可能出错的是**拒绝的时机**。

这决定了每项检查放在哪里。三元组自己就能定案的 —— 缺失的 `by=`、没有时间
的动作 —— 在写下它的地方被拒绝，因为之后写什么都补不回来。需要图的其余部分
才能判断的，同样在写下它的地方被拒绝，**除非有一个 batch 正开着**：那时图
还在组装中，问题会被挂起，在出口处再问一次 —— 那里图是完整的，答案是最终
的。两种情况都不会跳过任何检查，动的只是异常抵达的时刻。因此批量加载既能
强制它的条件，又不会让行的顺序决定结果；一旦失败，整块回滚，而不是留下一次
只应用了一半的导入。

两者都遵循和 `domain`/`range` 一样的两段式纪律：`add` 和 `act` 拒绝眼前这张
图就能定案的部分，剩下的由 `audit` 读完成品文件来看 —— 它调用的是 `_unmet`，
和写入路径调用的是同一个，所以两者不可能各走各的。`precondition-unmet`、
`action-has-no-actor` 和 `actor-contradicts-declaration` 是 error，
`unchecked-actor`（还没有人给执行者标类型）是 warning。加载永远不会因为行的
顺序被拒绝；谁先谁后由时钟决定。

条件按述语索引，**并且**按两端的节点索引，所以一个已经知道自己某一端的
步骤，会直接走到碰到它的那寥寥几条三元组上。一个两步条件的检查开销大约
50µs，无论图里是一千条三元组还是二十万条 —— 这正是它能负担得起在每一次
写入时强制、而不是只在 `audit` 里检查的原因。

边属性是**可以用 SPARQL 查询的**：每条带属性的三元组同时会被导出成标准的
RDF 具体化（reification：一个带 `rdf:subject/predicate/object` 和那些属性的
statement 资源），所以运维上真正值钱的东西 —— 备注、来源、调度 —— 不只是
能读，还能过滤和连接：

```sparql
# 来自某个文档的所有事实
SELECT ?s ?p ?o WHERE {
  ?st rdf:subject ?s ; rdf:predicate ?p ; rdf:object ?o ;
      t:prov "design_doc.md" }
```

这在 `db.sparql()`、`trikedb sparql`、MCP 的 `sparql` 工具和 HTML 控制台里
都一样能用（`rdf:` 在所有地方都已预先绑定）。具体化是从边属性生成的。
UPDATE WHERE 可以读到这个投影；删除生成出来的元数据会抛 ValueError。显式
插入的 RDF statement 仍然是普通事实。

**Workspace 文件**以只读方式把多张图 union 起来：

```yaml
graphs:                # 本地路径和远端 URL 可以随意混用
  finance:  finance.yaml
  platform: s3://team-bucket/kg/platform.yaml
```

union 里的每条三元组都带一个 `graph:` 属性标明来源；同名节点在成员之间自动
连接；写入会被拒绝，并返回指向成员文件的提示。

**让 `TrikeDB` 去组装 union，不要自己读成员再合并。** 有三个细节决定一个
union 里到底有什么，而弄错其中任何一个都是**静默的** —— 图只是比它所依据的
那些文件稍微贫瘠了一点：

- **节点属性是按键合并的，不是按节点。** 在两个成员里都声明过的节点，每个
  **键**取先出现的值，所以只有第二个成员才有的 `description` 依然会保留。
  整个字典直接取第一个成员的，会把它丢掉，而且任何地方都不会报错。
- **本体按述语合并**，说明由靠前的成员胜出。
- **三元组的 `graph` 属性是 workspace 里的键**，不是成员的文件名或路径。

`content_hash()` 是低成本地证明"你自己拼的 union 和 trikedb 拼的一致"的办法：
哈希相同，图就相同。


## 属性与标签

可以挂信息的地方有三处，知道该用哪一处，图就能保持干净：

| 挂在哪 | 数量 | 用什么设置 | 适合放什么 |
|---|---|---|---|
| **节点属性** | 每个节点键数不限 | `set_node()` / `trikedb node -a` | 关于实体本身的事实：`url`、`owner`、`schema`、`pii`…… |
| **边属性** | 每条三元组键数不限 | `add(..., **attrs)` / `-a k=v` | 关于*关系*的事实：`schedule`、`prov`、`deprecated`、`since`…… |
| **更多三元组** | 不限 | `add()` | 任何会被别的实体共享、或者你想查询的东西 |

有三个节点属性键在 UI 上有特殊含义（各取一个值）：

```python
db.set_node("svc-etl-01",
    label="etl-bot",    # 工作台里的显示名（节点 ID 仍是那个键 —— 永远不要改 ID，边指向的是它）
    type="bot",         # 颜色分组 + 图例条目
    level=2)            # flow 布局里的列（只有每个节点都有时才生效）
db.set_node("svc-etl-01", owner="data-platform", pii=False)   # set_node 是合并 —— 随时可以加键
```

```bash
trikedb node graph.yaml svc-etl-01 -a label=etl-bot -a type=bot -a pii=false   # true/false 会变成布尔值
trikedb node graph.yaml svc-etl-01          # 显示这个节点已知的一切
```

**多值事实：优先用三元组，而不是列表属性。** 节点可以存一个列表
（`aliases: [Tokyo, TYO]`），但把每个值写成独立的三元组，才能在 SPARQL 里
查询，也才能跨图连接：

```python
db.add("tokyo", "HAS_ALIAS", "TYO")     # SELECT ?a WHERE { t:tokyo t:HAS_ALIAS ?a } 能用
```

经验法则：*关于节点自身的元数据 → 属性；任何被共享、被计数、被查询的东西
→ 三元组。* 节点属性同样暴露给 SPARQL（作为字面量：`?x t:type "bot"`），
而且既然述语也只是名字，连述语本身都可以带属性
（`db.set_node("PROVIDES", since="2024")`）—— 这是 RDF 的做法。

## Python API

```python
from trikedb import TrikeDB, Triple, OntologyError
db = TrikeDB("graph.yaml", ontology={...})   # autosave=True 是默认值
```

变更会直接写回文件 —— 你 `add()` 了什么，磁盘上就是什么，和 CLI 一样。
这意味着每次变更都要整份重写一遍 YAML，所以批量导入应该用
`with db.batch():`（结束时保存一次，其他地方 autosave 照常），或者
`autosave=False` 配上你自己的 `save()`。用一次一条、每条都 autosave 的
`add()` 去装几万条三元组是平方级的，要花好几分钟；放进 `batch()` 里，
同样的加载只要几秒。

| 方法 | 做什么 |
|---|---|
| `add(s, p, o, **attrs)` | Upsert 一条三元组（s,p,o 相同则合并属性 —— 事件还会按时间区分，所以同一个动作跑两次仍是两条事实）。遇到未声明的述语、与已声明 `domain`/`range` 矛盾的链接、与已声明 `requires`/`by` 矛盾的动作，都会抛 `OntologyError`；绝对 URI 述语除外（OWL 元陈述） |
| `act(s, p, o, state=, by=, at=, **attrs)` | 执行一个动作：打上时间（`at=` 可覆盖，否则取当前）、追加事件、并把节点 `s` 移到 `state` —— 一次写入，要么全做要么全不做。是追加而不是合并：同一个动作两次就是两条记录 |
| `history(name, p=None, *, incoming=True)` | 这个节点身上发生过的一切，最新在前（同一天的并列按文件顺序）。**双向**：指*向*某个节点的事件也属于那个节点的记录，这正是让一个动作可以[被 promote 成宾语](#文件格式)、同时又不把它触及的东西从各自的历史里切断的原因。`incoming=False` 可以只看该节点作为主语的部分 |
| `state(name)` | 节点现在所处的状态：`act()` 写下的那个属性，否则是该节点**自己**最新一个事件留下的状态。刻意不采用双向视图 —— 指向一个节点的事件说的是"有事发生在它身上"，而不是"它取得了那个事件的状态"，所以一次留下 `applied` 的调价，不会让批准人也变成 applied |
| `declare_link(p, domain=, range=, requires=, by=, description=)` | 声明一个述语连接什么、什么时候可以执行、谁可以执行，此后即强制生效。`requires` 接受述语名、按共享变量连接的 `(s p o)` 模式（`?s`/`?o` 是动作自己的两端），或者两者混用。它会去丈量它被加入的那张图，如果已有的链接或动作与之矛盾就抛错。一次声明是把整个形状重新说一遍，而不是打补丁：你没写进去的部分就是撤销了 |
| `remove(s=, p=, o=)` | 删除所有匹配项；返回条数 |
| `triples(s=, p=, o=, **attrs)` | 模式匹配。`None` = 通配，`*`/`?` 为 glob，attrs 按精确值过滤 |
| `query([patterns])` | 用 `?变量` 做多模式连接（SPARQL 风格的 BGP，零依赖） |
| `sparql(q)` | SPARQL 1.1 读取，以及受支持的默认图更新。读取跑在 Oxigraph 上，写入跑在 rdflib 上（见 [速度](#速度)）。SELECT→行，ASK→布尔，INSERT/DELETE→三元组净增量。`t:` 和 `rdf:` 已预先绑定。节点名按字面变成 IRI —— `t:調査工程` 指的就是节点 `調査工程`。只有 IRI 承载不了的字符才会被转义，所以带空格的名字需要写成 `<urn:trikedb:Baltic%20states>`。带点的词（`location.location.events`）同样需要完整 IRI —— SPARQL 会把前缀名里的点读成数字 |
| `search(q, k=10)` | 语义搜索（`[semantic]` extra）：按意思而不是拼写给事实排序。`score`/`kind`/`node`/`chunk`/`chunk_text` 是返回结构自己的键；同名的属性会被保留为 `attr_<name>` —— "認証まわりの注意点"能找出关键词完全不重合的 keypair/MFA 事实。向量按句子缓存，所以一张只多了一条事实的图只需要重新编码一个句子（见[嵌入缓存](#嵌入缓存)） |
| `find(question, where=None, k=10)` | 混合检索（`[semantic]` extra）：先语义召回，再做一次硬性的结构化过滤（`where`：必须满足的节点属性字典，或一个 `(name, props) -> bool` 可调用对象）。返回 `{node, props, facts}` 结构 |
| `update(q)` | 显式执行 SPARQL Update（`sparql` 会把写入形式路由到这里） |
| `subjects(p=, o=)` / `objects(s=, p=)` / `predicates()` / `nodes()` | 去重的词项辅助方法 |
| `set_node(name, **props)` / `node(name)` | 节点属性（键数不限；`label`/`type`/`level` 在 UI 上有含义）。在 SPARQL 里作为字面量可查。修改已有的 `type` 会被拒绝（两个同名的东西会悄悄互相覆盖）—— 确实要改就传 `replace=True` |
| `batch()` | 上下文管理器：随便改，退出时保存一次。否则 `autosave=True` 会在每次变更时重写整个文件，在批量导入下是平方级的 |
| `import_file(path)` | 合并 CSV/TSV（s,p,o 表头）、Markdown（s/p/o 表格）、YAML、Turtle、N-Triples 或 JSON-LD |
| `read_file(path)` | 把一个来源文件里的三元组以 dict 返回，但不写进去 —— `import_file` 拆成两半，好让一份来源在合并之前先被判一遍 |
| `preview(incoming)` | 这些行会对图做什么，但不去做：每行一个判定（`conflict` / `rejected` / `update` / `new` / `same`），带上理由和对应的三元组。跑的是 `add()` 会跑的那些检查，顺序也一样，所以预览过了的写入不会在真写的时候失败 |
| `extract_prompt(text, relevant_to=, limit=, prompt=)` | 为一份文档生成抽取提示词，从**这张图**里搭出来：它声明的谓词（只能用这些）和它已经有的节点名（要沿用的写法）。`relevant_to` 让候选节点由语义搜索挑，而不是取前 `limit` 个（`[semantic]` extra）；`prompt` 指定 `trikedb.prompts` 里的哪一份 |
| `extract(text, llm=)` | 同一份提示词，连调用和解析一起。`llm` 是任何"输入提示词、返回文本"的 callable —— 故意不给默认值。只返回候选行，什么都不写；下一步是 `preview()` |
| `declare(pred, characteristic)` | RDFS/OWL 语义：OWL 的 `transitive` / `symmetric` / `functional` / `inverse_of:X`，或 RDFS 的 `subclass_of:X` / `subproperty_of:X` / `domain:X` / `range:X` —— 以一条可评审的三元组存下来 |
| `infer(apply=False)` | OWL-RL 物化（RDFS 分类与层级 + OWL 边；rdf/owl 记账噪声已抑制）；`apply=True` 会加入标记为 `inferred: true` 的事实 |
| `validate(shapes)` | 经 pySHACL 做 SHACL 校验 → `(conforms, report)` |
| `audit()` | 健康检查发现（见下文 `trikedb audit`） |
| `content_hash()` | 图内容的稳定指纹（会嵌进 HTML 导出里） |
| `to_html(path, title=, event_predicates=, layout=)` | 交互式工作台（见下文） |
| `to_rdflib()` / `to_jsonld()` | 互操作导出（RDF/SPARQL 视图） |
| `to_networkx(multigraph=True)` | 属性图投影（`[networkx]` extra）：节点属性 + 边的 label/attrs；可以在同一个文件上跑 networkx 算法（最短路径、中心性） |
| `TrikeDB(path, read_only=True)` | 以只读方式打开一张图；任何变更都会抛错。`reload()` 之后依然有效 |
| `TrikeDB(path, validate_on_load=True)` | 拒绝 audit 错误，包括手工编辑 YAML 中未声明的谓词；默认加载仍可用于修复 |
| `trikedb validate-nested FILE` | 检查嵌套格式中的三元组、工作流和 agent 输出引用是否已声明；与 audit 和 SHACL 分开 |
| `TrikeDB(path, sparql_engine="rdflib")` | 固定 SPARQL 引擎；默认是核心依赖 oxigraph，并以 rdflib 兜底 |
| `save(path=)` | 写出 YAML（本地或远端 URL）。`autosave=True` 会在每次变更时做这件事 |
| `.workspace` / `.read_only` / `.ontology` / `.path` | 状态属性 |

## CLI

API 能做的事，命令行都能做（`pip install trikedb`，或者
`uvx --from trikedb trikedb ...`）。会装上两个名字：`trikedb` 和更短的
`trike` —— 同一个命令，所以 `trike ui` 和 `trikedb ui` 可以互换：

| 命令 | 用途 |
|---|---|
| `trikedb init FILE [--template NAME] [--list] [--force]` | 写出一张起始图，让你第一眼看到的不是一个空文件 |
| `trikedb add FILE S P O [-a k=v]...` | 添加一条带属性的三元组 |
| `trikedb rm FILE [-s] [-p] [-o]` | 删除匹配的三元组 |
| `trikedb query FILE -w "?s PRED ?o" [-w ...]` | 模式连接（表格或 `--json`） |
| `trikedb sparql FILE "SELECT/INSERT..." [--base IRI]` | SPARQL 1.1 读写（写入会落盘） |
| `trikedb search FILE "query" [-k N]` | 对事实和节点做语义搜索（`[semantic]` extra） |
| `trikedb import FILE SRC... [-n\|--dry-run] [--json] [--shapes SHAPES.ttl] [--base IRI]` | 合并 CSV/TSV/Markdown/YAML/Turtle/N-Triples/JSON-LD。`--shapes` 用指定的 base IRI 在保存前验证候选图；`--dry-run` 只预览、不写入。两者不能同时使用 |
| `trikedb extract FILE DOC [-o OUT] [--relevant-to TEXT] [--limit N]` | 打印这份文档的抽取提示词，由这张图自己的谓词和节点搭成。它不调用任何东西 —— 模型是你的。`DOC` 可以是 `.docx` 或任意文本文件；读 `.docx` 只是打开那个 zip，不引入依赖，标题、列表项和表格会作为 Markdown 保留 |
| `trikedb node FILE NAME [-a k=v]...` | 显示一个节点（属性 + 边）或设置属性 |
| `trikedb ontology FILE [--set P=desc] [--link P=domain>range]` | 显示 / 扩展述语词表。`--link INGESTS_TO=job>table` 声明一个形状并即刻生效；任意一侧都可以留空，也可以用 `a\|b` 写多个类型 |
| `trike act FILE S P O [--state] [--by] [--at] [-a k=v]...` | 记录你做过的事：节点移到新状态，日志留下这次执行 |
| `trike history FILE NAME` | 一个节点身上发生过什么，最新在前，以及它现在所处的状态 |
| `trikedb stats FILE` | 每个述语的三元组数、节点数 |
| `trike ui [FILE]` | 在浏览器里打开工作台。文件参数可选：有 `workspace.yaml` 或 `graph.yaml` 就用它，否则用目录里唯一的那张图，再否则用其中唯一的那个 workspace（union 不算竞争候选 —— 它本来就包含其他几张） |
| `trike ui generate [FILE] [-o] [--title] [--events P1,P2] [--layout auto\|flow\|free]` | 把工作台写成一个可以发布的文件。（`trikedb html` 仍然可用、效果相同，只是名字挪到了 `ui` 下面） |
| `trikedb turtle FILE [--base IRI]` | Turtle 输出到 stdout |
| `trikedb jsonld FILE [--base IRI]` | JSON-LD 输出到 stdout |
| `trikedb validate FILE SHAPES.ttl [--base IRI]` | SHACL；有违规则退出码 1（适合 CI） |
| `trikedb infer FILE [--apply]` | OWL-RL 推理；`--apply` 会把带标记的事实落盘 |
| `trikedb check FILE [--html PATH]` | 解析检查 + 通过内嵌内容哈希检测 HTML 是否过期 |
| `trikedb audit FILE [--json] [--strict]` | 健康检查发现；有 error 则退出码 1（`--strict`：warning 也算） |
| `trikedb mcp FILE` | 走 stdio 的 MCP 服务器 |
| `trikedb serve FILE [--host] [--port] [--token] [--oauth-issuer] [--public-url] [--oauth-audience] [--required-scope] [--actor-claim] [--stateless]` | 基于 Streamable HTTP 的 UI + REST + MCP |

所有 `FILE` 参数都接受本地路径、`s3://`/`gs://`/`https://` URL
（`[remote]` extra）、以及 workspace 文件。

### 从模板开始

空文件是比错文件更糟的起点：屏幕上什么都没有，就没有任何形状可以让你反对。
`trikedb init` 会写出一张小图，里面已经有词表、节点类型和几条事实，
于是第一次编辑是修正，而不是发明。

```bash
trikedb init --list                              # 有哪些模板、各自适合做什么
trikedb init                                      # 创建图
trikedb init graph.yaml --template agent-memory  # 写出一份
trikedb connect codex                            # 把当前选中的图注册到 Codex
trikedb connect claude                           # 注册到 Claude Code
trikedb init --mcp-client claude-code             # 也创建 Claude Code 的 MCP 配置
trikedb init graph.yaml --template minimal --force   # 覆盖已有文件
```

| 模板 | 适合做什么 |
|---|---|
| `agent-memory` | 你的 agent 总是搞错的那些系统事实 —— 作业、表、负责人、两个相似的东西里哪个是在跑的 |
| `service-map` | 谁调用谁、谁负责、哪一个已经废弃 |
| `decision-log` | 没有先获批就无法记录的变更：`requires` 和 `by` 直接加在动作上 |
| `minimal` | 三条事实，别的什么都没有，从这里往上搭 |

TrikeDB 的必需 agent 基本规则作为内置 MCP server instructions 发送，先于任何工具调用。
它不保存在图谱或 Markdown 文件中，也不会作为可编辑 playbook 显示在本体编辑器里。
组织专属的附加规则可以作为全局 playbook 定义在图谱中，并在内置规则之后发送。
`init` 默认不创建 MCP 客户端配置。从项目目录运行 `trikedb connect codex` 或
`trikedb connect claude`，会通过已安装的客户端 CLI 注册当前选中的图。Codex 写入用户配置；
Claude Code 写入项目的 `.mcp.json`。旧的 `--mcp-client claude-code` 选项仍然可用。

不带 `--force` 时，`init` 拒绝覆盖已经存在的文件。文件就是数据库，
所以这里的覆盖丢掉的不是一份草稿 —— 是整个数据库。每个模板在
`trikedb audit` 下都是干净的，这也让它们成了"一张能通过自己检查的图"
最短的实例。

## 抽取：丢进一份文档，得到审过的事实

往图里填东西的第三种方式：手打事实、让 agent 写，再往下就是直接丢一份文档
进来。它是适配器而不是内核的一部分 —— `extract` 在 `db` 之上，被调用时才
import，而且除了 trikedb 自己什么都不 import（有测试盯着）。这里没有任何
代码会去调模型。发那次调用的是你，或者你正在对话的智能体，或者你粘贴进去的那个
聊天窗口；trikedb 出的是提示词，以及对答案的判定。

```python
rows = db.extract(text, llm=anthropic())   # 或者拿 db.extract_prompt(text) 自己去调
for f in db.preview(rows):                 # 对着图判定；这时候还什么都没写
    print(f["verdict"], f["triple"], f["detail"])

db.preview(db.read_file("answer.md"))      # 对手头的文件做同样的判定
```

提示词是从"它将要写进去的那张图"里搭出来的，这就是全部的诀窍：能用的谓词是
本体声明过的谓词，给出的实体名是文件里已经有的节点，每个声明过的
`domain`/`range` 就作为这一行该长什么样进去。一个先猜词表、事后再被纠正的
抽取器，猜错的那些事实已经花掉了；一个上来就拿到词表的抽取器，根本不会写
出来。

`llm` 是任何"接提示词、返回文本"的 callable —— 不管哪家 SDK 都能三行包住，
其中五家写在
[examples/advanced/extract_providers.py](https://github.com/RyutoYoda/trikedb/blob/main/examples/advanced/extract_providers.py)
里。或者把前后两半放到 shell 里跑，中间夹一个人或者一个聊天窗口：

```bash
trikedb extract graph.yaml report.docx -o prompt.txt # 贴到任何模型里
trikedb import graph.yaml answer.md --dry-run        # 这份答案会做什么
trikedb import graph.yaml answer.md                  # 实际做了什么
```

`report.docx` 不是特例：文档参数接受 `.docx` 或任意文本文件，而读 `.docx` 只是打开
那个 zip、读里面的 XML，不会装任何东西。标题、列表项和表格会作为 Markdown 保留 ——
一条事实出自哪一节、哪些行是彼此独立的事实，是抽取器能拿到的大部分信息。批注和脚注
不读：页边的一句话，在有人拍板之前不该变成三元组。Google Docs 可以直接导出 Markdown
（文件 → 下载 → Markdown），那条路根本用不上这些。Python 侧同一个读取器是
`trikedb.importers.read_document(path)`，它返回交给 `extract_prompt` 的文本。

文本文件按 UTF-8 读；带字节序标记的，就按它自己声明的编码读 —— Excel 和记事本都会
写这个标记，所以一个人最可能拿到的文件其实已经自报了家门。既没有标记又不是 UTF-8
的文件会被拒绝，而不是靠猜去解码：猜错会把文档变成「看着像那么回事」的另一份东西，
比报错更糟。错误信息会给出文件名，以及转换它的那行 `iconv`。

**文档本身不算事实之一。** 文档的头是文件里最醒目的字符串，所以模型第一个交还的
实体往往就是它 —— 而这一行恰恰是下游无论如何都修不回来的那一类：图里会长出一个
代表*文件*的节点，和这份文件所谈论的人与系统并排站着。因此提示词会点名这个头并
说明不要写它，并把同一条规则用在标题、章节号、图表题注、「本书」上，也用在事件上：
修订历史看起来和事件表一模一样，但它不是事件。头是从文档真实到达的形态里读出来的
—— Markdown 或 Word 任意层级的标题、Setext 下划线、YAML / TOML front matter、
转发邮件的 `Subject:`。没法诚实地点名时，它什么都不返回，而不是去猜。在 Python
一侧，这个检测就是 `trikedb.importers.document_title(text)`，而
`graph_filename(title)` 是这个头所对应的 YAML 名 —— 如果你要把这份文档的事实放进
一个独立的图，那里才是它该在的地方，而不是作为图中的一个节点。
`trikedb extract` 会把两者都打印出来。

`--dry-run` 本身就值得用，而且对任何来源都有效。判定按严重程度排，会让它以
1 退出的是 `conflict` 和 `rejected` 这两个：

| 判定 | 意思 |
|---|---|
| `conflict` | 这个谓词被声明为 `functional`，而主语已经持有另一个宾语。这不是相似度打分，是本体能证明的矛盾。它是一个要交给人的问题，不是挑一个了事 |
| `rejected` | `add()` 会拒绝这一行 —— 未声明的谓词、与 `domain`/`range` 相抵触、缺 `requires`/`by` —— 这里带着理由报出来，而不是抛出来 |
| `update` | 同一条事实已经在了，只是属性不同；detail 里列出会变的键 |
| `new` | 还没有。如果图里已经有同样的 s/p/o 只是日期不同，detail 会说出来 —— 在它落到旧行旁边之前值得再看一眼 |
| `same` | 已经在图里，且没有变化 |

模型写的每一行都在 `prov` 里带一句原文短引用，于是幻觉可以用子串比对来查，
而不必再叫一个模型来判。

提示词正文作为数据放在 `trikedb.prompts` 里（`names()` / `summary(name)` /
`render(name, **fields)`），这样抽取准确率的改动就以一份人能读的 diff 出现。
受约束提示词的对照组、也就是不加约束的基线 `triples-naive`，同样放在它旁边，
而不是藏在某个脚本里。案例、标准答案和评分器在
[evals/](https://github.com/RyutoYoda/trikedb/tree/main/evals)；那里一个分数
都没有提交，因为提交下来的分数只代表某一天的某一个模型。

## MCP：给 agent 的本体层

十七个工具，一份服务器定义，两种传输方式：

| 工具 | 类型 | 说明 |
|---|---|---|
| `sparql` | 读/写 | `t:`/`rdf:` 前缀已预绑定；更新会落盘 |
| `search` | 读 | 面向模糊问题的语义搜索（`[semantic]` extra） |
| `find` | 读 | 混合检索：语义召回 + 结构化 `where` 过滤（`[semantic]` extra） |
| `match` | 读 | 带属性的模式匹配 |
| `get_node` | 读 | 属性 + 出边/入边 |
| `history` | 读 | 一个节点的事件，最新在前，外加它现在所处的状态 |
| `ontology` / `stats` | 读 | 词表（含已声明的形状）/ 概况 |
| `add_triple` / `set_node` / `remove_triples` | 写 | 受本体守卫，自动保存 |
| `act` | 写 | agent 记录自己做了什么：追加事件，并把节点移到新状态 |
| `import_source` | 写 | 确定性的文件摄取 |
| `extraction_prompt` | 读 | 丢进去一份文档，拿回该照着做的指令 —— 里面带着这张图的谓词和它已经有的实体名 |
| `preview_triples` | 读 | 在写任何东西之前，每行给一个判定：抽取和写入之间的那一步 |
| `add_triples` | 写 | 一次写多条事实，要么全写要么全不写 —— 有一行被拒，就不会留下半截抽取 |
| `agent_workflow` | 执行记录 | 列出、开始、推进和恢复已声明的工作流；见 [Agent Workflow MCP](#agent-workflow-mcp) |

```bash
# 本地（stdio）—— 由 agent 会话自己拉起服务器
claude mcp add kg -- uvx --from 'trikedb[mcp]' trikedb mcp /abs/path/graph.yaml

# 远程（Streamable HTTP）—— 一个服务器，整个团队用
trikedb serve s3://team-bucket/kg/graph.yaml --port 8080 --token $SECRET
claude mcp add kg https://kg.internal:8080/mcp --transport http \
  --header "Authorization: Bearer $SECRET"
```

`trikedb serve` 用一个进程开出三扇门：`/`（工作台 UI，始终是最新的）、
`/sparql`（REST：`POST {"query": ...}` → JSON）、`/mcp`。

### 认证

两套机制，都覆盖全部三扇门：

| 参数 | 是什么 | 用在哪 |
|---|---|---|
| `--token SECRET` | 一个静态 Bearer token | 脚本、CI、可信网络 |
| `--oauth-issuer URL` | 对接你自己 IdP 的 OAuth 2.1（`[oauth]` extra） | claude.ai / ChatGPT 这类 UI，按用户区分身份 |
| `--actor-claim CLAIM` | 用哪个 JWT claim 表示调用者（默认 `sub`） | 用一个可读的名字给动作签名 |

```bash
pip install 'trikedb[serve,oauth]'
trikedb serve graph.yaml \
  --public-url   https://kg.example.com \
  --oauth-issuer https://idp.example.com/ \
  --required-scope kg:read
```

trikedb 只充当**资源服务器**——它校验 JWT，从不签发 JWT，所以没有授权
服务器、会话存储或用户表需要运维。收到第一个请求时，它会去发现 issuer
的元数据（`/.well-known/openid-configuration`，退回到
`/.well-known/oauth-authorization-server`），缓存 JWKS，然后对每个 token
校验签名、`iss`、`exp` 和 `aud`。

- **Audience** 默认是 `<public-url>/mcp`，也就是客户端按 RFC 8707
  `resource` 参数送来的那个标准 MCP URI。你的 IdP 必须签出带这个 `aud`
  的 token，或者把 `--oauth-audience` 指向它实际使用的标识符。正是这项
  检查，挡住了一个签给别的服务的 token 来打开这张图。
- **Scope** 从 `scope` 读取，也从某些 IdP 改用的 `scp` 和 `permissions`
  claim 读取。每一个 `--required-scope` 都会被强制；少一个的 token 会拿到
  `403 insufficient_scope`，并被告知缺的是哪个。
- **Discovery** 发布在 `/.well-known/oauth-protected-resource/mcp`
  （RFC 9728），且无需 token 即可访问 —— 匿名请求 `/mcp` 会得到 `401`
  和一个指向它的 `WWW-Authenticate` 头，连接器就是靠这个把登录流程启动起来的。
- **客户端注册**发生在你的 IdP 那边，trikedb 完全不参与。客户端和
  IdP 必须支持相同的注册方式，例如动态客户端注册（DCR）、Client ID
  Metadata Document，或手动预先创建 client id。具体可用方式因客户端和
  IdP 而异，请按它们当前的连接说明操作。
- **身份是签名，不只是门禁。** 经由 `/mcp` 写入的动作，`by` 会由 token
  填上，而写了别人名字的 `by` 会被拒绝 —— 见
  [一个动作是谁做的](#一个动作是谁做的)。

#### 一个动作是谁做的

`by` 是那个说明"谁做了这件事"的属性，而
`declare_link("APPROVED_BY", by="approver")` 是"只有审批人可以"的声明。
在一个会做认证的传输通道上，trikedb 自己来填 `by`，而不是相信调用方打进来的内容：

| 情况 | `by` 会怎样 |
|---|---|
| OAuth 下的 `act`，没写 `by` | 打上调用者的身份 |
| OAuth 下的 `act`，`by` 写的是别人 | `OntologyError` —— 写入被拒绝 |
| OAuth 下对声明了 `by` 的述语调用 `add_triple` | 打上调用者的身份 |
| OAuth 下对普通述语调用 `add_triple` | 留空 —— 一条事实不是一次行为 |
| 静态 `--token`、stdio，或作为库使用 | 和以前完全一样：你传什么就是什么，不传就没有 |

token 里的身份（`auth0|ryuto`）不是图认识这个人时用的名字，所以用一个
`subject` 节点属性把两边对上：

```yaml
ontology:
  predicates: {}
  nodes:
    Rune Halvorsen: {type: approver, subject: "auth0|ryuto"}
    crm-sync-job: {type: bot, subject: "auth0|bot"}
```

- 被映射到的那个节点名才是会被打上去的名字，而它的 `type` 才是已声明的
  `by` 要核对的对象。所以上面那个 bot 的 token 根本写不了 `APPROVED_BY`
  —— 不是因为它传了错的名字，而是因为它一个都没传，而它拥有的那个身份是 `bot`。
- 在任何地方都没有 `subject` 的身份，会被原样打上去。零配置也照样产出
  带签名的事件；只不过签的是 IdP 的 subject。
- 两个节点声称同一个 `subject` 是错误，不是抛硬币 —— 一个身份就是一个行为者。
- `--actor-claim email` 改用 `email` claim 来签名。缺少所配置 claim 的
  token 会被明确拒绝，而不是退回 `sub`，因为一个有时候是另一种名字的签名，
  比没有签名更糟。
- **这张映射表不允许被已认证的调用方写。** 只要请求带着身份，带 `subject`
  属性的 `set_node` 就会被拒绝 —— 一个能给自己起名的行为者不是行为者。
  它是被策展的数据，和本体一样。

#### 你的 IdP 需要提供什么

任何 OAuth 2.1 / OIDC 提供方都能用 —— trikedb 里没有任何厂商特定的东西。
四项要求，每项都有一条命令可以查：

| 要求 | 怎么查 |
|---|---|
| 在 issuer 上发布元数据 | `curl -s https://idp.example.com/.well-known/openid-configuration \| jq '{issuer, jwks_uri, registration_endpoint}'` |
| 用非对称密钥（RS256/ES256/PS256）把 access token 签成 JWT | token 有三段、用点分隔；拿到一个不透明字符串，说明 IdP 不知道这个 token 是给哪个 API 的 |
| 把 `<public-url>/mcp` 放进 `aud` | 解一个真 token 看看：`python -c "import jwt,sys;print(jwt.decode(sys.argv[1],options={'verify_signature':False}))" "$TOKEN"` |
| 让 MCP 客户端能拿到 client id（按客户端支持情况使用 DCR、CIMD 或手动注册） | 上面元数据里的 `registration_endpoint`，或者你那家提供方的应用列表 |

各家提供方的差别主要在这些东西放在控制台的哪里。如果 token 回来的是不透明
字符串而不是 JWT，去找 "default audience"（或等价的）设置 —— 通常就是它。
如果动态注册的客户端被拒，去找第三方应用单独的默认权限设置：在 API 上
放开"所有应用"，往往**并不**覆盖自己注册进来的客户端。

trikedb 这一侧则完全不用 token 就能验证：

```bash
curl -s  https://kg.example.com/.well-known/oauth-protected-resource/mcp | jq
curl -si https://kg.example.com/mcp -X POST -d '{}' | grep -i www-authenticate
```

第一条必须列出你的 issuer，第二条必须指回第一条。

#### 不工作的时候

| 症状 | 原因 | 处理 |
|---|---|---|
| token 看起来没问题却 `401` | `aud`、`iss` 或 `exp` 对不上 | 解开 token（见上）；`aud` 必须等于 `<public-url>/mcp`，否则设 `--oauth-audience` |
| `403 insufficient_scope` | token 少了某个 `--required-scope` | 在 IdP 上授予那个 scope，或者去掉这个参数 |
| 登录成功**之后**才 `421 Misdirected Request` | `Host` 头不被信任 | 传 `--public-url` —— 这不是认证失败，尽管看起来很像 |
| 连接器压根到不了登录界面 | discovery 或客户端注册失败 | 跑上面那两条 `curl`，再检查 `registration_endpoint` |

远程 MCP 客户端需要一个公网 HTTPS 端点 —— `localhost` 连不上，所以开发时
用隧道。另外注意 `--public-url` 还会把那个主机名加进 SDK 的 DNS rebinding
防护白名单，而它默认只信任 localhost：**任何**部署在代理或隧道之后的场景
都需要这个参数，无论用不用 OAuth。

### 部署

服务器是一个没有本地状态的进程，所以任何容器托管都能跑 —— Cloud Run、
ECS、Fly、一台 VM：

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

有三件事必须弄对，弄错的表现都很让人困惑：

- **`--host 0.0.0.0`。** 默认绑在 loopback 上，从容器外面够不着。
- **`--public-url` 是必需的，不是可选的。** 请求到达时 `Host` 头里是
  负载均衡器的主机名；不带这个参数的话，它们会在认证成功**之后**被
  `421` 拒掉。那些在部署时才分配 URL 的平台（Cloud Run）需要部署一次
  才知道 URL，再部署一次把它用上。
- **如果 agent 会往里写，就把图放在远程存储上**（`s3://`、`gs://`、
  `https://` —— `[remote]` extra）。容器文件系统是易失的，所以用 `COPY`
  烤进镜像的图，会在下次部署时丢掉全部写入。远程存储也让多个副本共享
  同一张图；写入是后写者落地，所以要么把写路由到单个副本，要么把它们
  保持成经过 git 评审的批次。

#### `--stateless`

默认情况下 MCP 传输层会在第一个请求时发一个 `Mcp-Session-Id`，并要求
后续每个请求都带回来。这个会话活在某一个进程的内存里，于是有两种部署会坏掉：

- **多于一个副本。** 在副本 A 上开的会话，副本 B 不认识，所以一个做了
  负载均衡的部署会随机回 `400 Bad Request: Missing session ID`。
- **不把会话带下去的客户端。** 并不是每个 MCP 客户端都会把那个头回传；
  不回传的那个会在连上之后立刻拿到同样的 400，看起来像服务端故障，其实不是。

`--stateless` 去掉会话跟踪，每个请求各用各的传输，于是任何副本都能应答
任何请求，也不需要携带任何头。MCP 工具做的事没有一件需要会话，所以唯一
放弃的是 SSE 的可续传。认证不受影响 —— 每个请求仍然校验 token。

要跑多个副本，或者碰到一个卡在那个 400 上的客户端，用的就是这个参数。

#### 并发写入

保存会重写整个图文件。本地文件在锁下比较内容哈希，S3 使用条件 ETag 检测冲突。旧版本写入会抛出 `ConcurrentWriteError`，MCP 会重新加载并重试请求的变更。

有两条限制值得知道：

- **其他远程文件仍是后写者胜。** `gs://`、`az://` 和纯 `https://` 尚无条件写。
  同一主机、同一用户的 TrikeDB 进程通过本地锁协调；不使用该锁的外部编辑器
  若恰好与保存同时进行，仍可能发生竞态。
- **长期运行的远程副本不会逐次看见变化。** MCP/REST 在每次请求前检查本地
  文件；远程副本则在写入冲突或显式 reload 前保持内存中的快照。

## agent 应该怎么读一张图

三种访问方式，按*问题的形状*来挑 —— 而且它们是层层递进的，不是互相竞争的：

| 方式 | 适合的问题 | 保证 |
|---|---|---|
| **整份文件读一遍** | "这里有什么？""有什么约定我该知道？"—— 你还不知道该问什么 | 什么都看得见（到 ~1k 条三元组都还舒服） |
| **`query` / `sparql`** | "谁能访问 X？""A 依赖 B 吗？"—— 你已经知道词表 | 确定且完整 |
| **`search`** | "認証まわりの注意点は?" —— 你不知道节点名或述语名 | 有排序的候选，没有保证 |

面对一个模糊问题的递进路线：**`search` 找到一个落脚点 → `sparql`/`match`
去验证并展开 → 回答**。语义搜索是索引，SPARQL 才是证明；绝不要在没有确认
三元组的情况下，凭一个搜索命中就断言一个事实。对小图来说，整份文件读一遍
就替代了第一步。（每一级的文件大小限制实测见
[SCALING.md](SCALING.md)。）

## HTML 工作台

`to_html()` / `trike ui generate` 生成单个 HTML 文件。默认从 CDN 加载
vis-network 和 Oxigraph。Python 的 `offline=True` 或
`trike ui generate --offline`（旧 `trikedb html` 也支持）会嵌入固定版本的
JS/WASM 和许可证声明；文件更大，但可从无网络的 `file://` 打开，包括 SPARQL。

- 普通知识图使用力导向布局，已声明工作流使用从左到右布局（`--layout auto`
  仅在声明了工作流顺序时选择流程布局）；
  workspace 会把每个成员图铺成自己的一格，并带上按图过滤的 chip
- 点一个节点 → 详情面板（全部属性、URL 自动变链接、出入边）
- 可点击的图例：勾选某个节点类型来过滤节点，点某个述语的色块来隐藏/显示
  它的边（可以和图 chip 叠加）
- 对节点 id、label、节点属性、边属性和自由文本事实做全文搜索 —— 边打边出
  实时计数，Enter/Shift+Enter 在命中之间来回跳，而 **text2sparql** 会把这次
  搜索变成控制台里一条可编辑的 CONTAINS 查询
- 浏览器内的 SPARQL 控制台（Oxigraph WASM，按需从 CDN 加载）
- 动作层：带时间属性（`at:`、`when:`、`date:`……）的三元组，就是其主语身上
  的一个变更事件 —— 节点的 label 显示最新的 `state:`，详情面板按最新在前
  显示历史，入向事件也包含在内并标上 `←`。事件被画在它发生的地方：
  **在两个对象之间的那条线上**，用动作的颜色，标上它的日期和它留下的状态。
  点任意一条线，就会打开它所挂靠的那个节点。同样这些事件还会按时间顺序
  在底部排成一条带 —— 这是读图本身给不了的东西 —— `events` 按钮可以把它
  收起再展开，点它的标签会把整份日志打开在面板里。不是实体的事件载荷会被
  画成红色菱形；那是在提示你把这个事件 promote 掉，而不是一个已经完成的形状
  （`--events AFFECTED_BY` 可以钉死哪些述语算数）
- 明暗切换（会记住），内嵌内容哈希供 `trikedb check` 用
- 右上角齿轮菜单可切换语言、明暗主题、节点形状和边线样式。默认使用圆形节点和直线；
  事件标记仍为菱形。菜单中的 Graph guide 解释图形符号并链接到完整说明。

## Agent Workflow MCP

标准 MCP 服务器新增一个 `agent_workflow` 工具，原有工具不变。它读取
`workflow` / `process_step` 节点及 `HAS_STEP` / `NEXT_STEP` 关系；
`ontology.workflows:` 简写和保存后的规范格式均可使用。步骤的 `agent:` 可声明建议工具
`tools`、开始条件 `entry`、成果物 `outputs` 和完成门槛 `gates`。
门槛种类包括 `test`、`e2e`、`review`、`manual`。

操作包括 `prepare_task(query)`、`list(task_id)`、`select(query, task_id)`、`recommend(query, task_id)`、`start(workflow_id, task_id)`、`next`、`complete`、`choose`、
`skip`、`read_skill`、`read_playbook` 和 `resume`。`select` 按 ID、名称、摘要和步骤名称进行词面匹配，返回候选
及匹配词，不会自动开始执行。完成步骤须提交所有成果物与门槛证据。普通分支仍表示
并行的必需工作；声明 `next_mode: choose_one` 后，完成该步骤即可用 `choose`
选一个后续步骤并记录理由，其他路线会标为跳过。`skip` 仅适用于声明
`agent.skippable: true` 的可执行步骤，而且必须说明理由。定义变更后旧执行仍可读取，
但不能继续，须开始新的执行。

候选匹配使用轻量词面启发式，不是语义搜索或日语形态分析。日语字符对可能只是片段，
请检查匹配词后再明确选择。

### 谓词由图定义，只有部分关系接入 agent workflow

`ontology.predicates` 中的谓词是使用者为当前图定义的词汇，不是 TrikeDB 的封闭列表。
`READ`、`WRITES_TO`、`REFERENCES`、`FOLLOWS`、`DOCUMENTED_IN`、`HAS_CONVENTION` 等关系
仍是图事实；agent 可通过 `match` / `sparql` 查询，并结合谓词说明和关联节点理解。普通关系并不
意味着 agent 看不到它，只表示该关系本身不会强制操作，也不会自动加入 `agent_workflow` 执行计划。

`agent_workflow` 与少数名称集成：`HAS_STEP` / `NEXT_STEP` 定义工作流结构；步骤通过 `USES`
关联的 `mcp_server` 会显示为可用连接。若宿主配置了可信执行器，`execute_step` 可通过该连接调用；
YAML 本身不提供连接凭据、工具目录或实际 MCP 连接。`USES` 关联的 `skill` 则由 TrikeDB 读取其
Markdown，并在步骤完成前确认已传递。工作流通过 `READ_PLAYBOOK`（旧名 `HAS_PLAYBOOK`）关联的
手册也由 TrikeDB 读取，并要求在执行或完成步骤前阅读。这些是 TrikeDB 的集成约定，不是 W3C
标准谓词。其他谓词仍是 agent 可查询和解释的自由图词汇。

工作流级 Markdown playbook 使用 `type: playbook` 节点，声明图文件目录内的相对 `.md`
`path` 和可选整数 `priority`（0–100），再用 `READ_PLAYBOOK` 三元组连接工作流。旧图谱中的 `HAS_PLAYBOOK` 仍可读取。
`recommend(query)` 会检索步骤与关联 playbook 的名称、说明和 Markdown 正文，返回匹配词、理由和优先级；
优先级只用于相关度相同时排序，不会自动启动工作流。显式选择并 `start` 后，用
`read_playbook(run_id, playbook_id)` 读取每份关联文件。私有执行记录只保存内容哈希，
读取前不能执行或完成步骤。这只能证明内容经 MCP 传递，不能证明 agent 遵从了指示；
强制条件应放入机器验证的 workflow gate。文件需为 UTF-8 且不超过 200 KB；拒绝目录
外路径和越界符号链接。不从 URL 获取文件，也不运行 Markdown 中引用的脚本。参见
[虚构的定义](../examples/advanced/agent_playbook.yaml)和[Markdown 示例](../examples/advanced/playbooks/sample-review.md)。

若要在选择工作流前向所有任务提供共享指南，请不要将其连接到某个工作流，而是声明
`type: playbook` 节点并设置 `scope: global` 和图目录内的相对 `.md` `path`。
可选 `priority` 为 0–100；全局 playbook 按优先级降序传递，优先级相同则按 ID 排序。
Agent 首先调用 `prepare_task(query)`，获得 Markdown 正文和短期 `task_id`；若传输提供经过验证的调用者身份，task ID 会绑定到该身份。
任务文本与 Markdown 正文不会存入执行记录。正文随 `prepare_task` 返回时即记录为已传递；随后调用 `recommend(query, task_id)`
查看候选并明确选择。配置了全局 playbook 时，`list`、`select`、`recommend` 和 `start` 会拒绝
缺失、过期、重放或过时的 task ID，并将工作流选择记录到该 task ID。
`start` 仅接受使用同一 task ID 返回的候选工作流，并在执行记录中保存已传递文件的哈希。每个文件需为
UTF-8 且不超过 200 KB，合计不超过 1 MB。这只能证明 MCP 在开始执行前传递了指南，
不能证明模型实际阅读、理解或遵从；单凭 MCP 指令也无法强制主机对每个输入都调用 TrikeDB。
关键要求应放入机器校验的 workflow gate。参见[虚构示例](../examples/advanced/agent_global_playbook.yaml)。
未配置全局 playbook 时，`prepare_task` 返回空列表和 `task_id: null`，现有
`list` / `select` / `recommend` / `start` 调用保持原样。

Cloudflare Worker 示例也支持此流程。请应用 D1 任务上下文和工作流运行记录的迁移，并启用
`WORKFLOW_RUNS` binding。没有该 binding 时，全局任务准备和运行操作会返回配置错误。Worker 只会打包
图中关联的 Markdown，不会获取远程 skill，也不会执行外部 MCP 工具。详见
[Worker README](../mcp/cloudflare-worker/README.md)。

全局 playbook 是工作流选择前使用的独立根节点，因此有意不连接到工作流。不要为了消除
`orphan-node` 警告而添加 `READ_PLAYBOOK`。在 2.2.2 中，`audit` 可能将其报告为警告；这不是错误，
不会阻止图加载。

普通引用仍由 agent 报告。对 `test` / `e2e` 门槛，`verifier: junit` 会读取
`TRIKEDB_AGENT_WORKFLOW_EVIDENCE_DIR` 中相对路径指向的 JUnit XML，确认有测试且
没有失败、错误或跳过。`verifier: github_actions` 会通过 API 核对已声明的
`repository` 与 `subject_artifact` 中的提交 SHA，并要求运行成功完成。私有仓库的
令牌只放在运行环境的 `TRIKEDB_GITHUB_TOKEN`，不写入 YAML。可选的 `execute_step`
仅通过宿主显式配置的可信 MCP 执行器调用声明的工具；标准服务器未配置时拒绝执行。
`agent.affects` 声明预期影响，不能单凭工具返回值证明实际效果。参见[虚构的分支示例](../examples/advanced/agent_workflow_decision.yaml)。执行记录保存在
本地 SQLite 中，不写入本体 YAML。在容器中应将
`TRIKEDB_AGENT_WORKFLOW_STATE_DIR` 指向持久卷。OAuth 调用方只能恢复自己的
执行。多个主机共享执行需要另行实现共享存储。只读 Cloudflare Worker 示例也提供此工具：
它将图谱 YAML、global 或工作流关联的本地 Markdown playbook，以及工作流关联的本地 skill 一起打包，运行记录保存到可选的
D1 数据库。未配置 D1 时，仅对没有 global playbook 的图谱可使用 `list`、`select` 和 `recommend`；该 Worker 不会执行外部
MCP 工具，也不支持 URL skill。详情请参阅[英文契约](REFERENCE.md#agent-workflow-mcp)。

## 图存在哪里

存储之上的那一层，从头到尾只要求"一整份文档"，所以目的地是可换的，
别的什么都不变：SPARQL、MCP 工具、SHACL 和 `to_networkx`，无论字节在哪里
行为都一模一样。

**对象存储** —— `TrikeDB("s3://bucket/kg/graph.yaml")` 通过 fsspec 读写
（`[remote]` extra）。认证交给标准的 AWS 凭据链（环境变量、profile、SSO、
IAM 角色）；trikedb 不存任何凭据，你的 bucket policy 就是访问控制。
装上对应的 fsspec 后端之后，`gs://`、`az://` 和只读的 `https://` 也是一样的。

Snowflake、BigQuery 和 Databricks 的现有表可通过单独的[只读 R2RML 虚拟图](VIRTUAL_GRAPH.md)访问。定义和映射保存在文件中，源数据仍留在数据库中。

## 速度

本体的 YAML/JSON 文件会加载到内存中。`.json` 读取更快，但差异更难审阅。R2RML 虚拟图在查询时读取源数据库，将基本条件下推至 SQL；SPARQL 连接由 RDFLib 处理，完整导出可能扫描整个源表。参见[虚拟图映射](VIRTUAL_GRAPH.md)。

## 校验与推理

- **SHACL**（`[shacl]`）：真正的形状约束 —— 基数、取值范围 —— 针对
  `urn:trikedb:` 命名空间。`trikedb validate` 可以直接用在 CI 里。

  字符串节点 `type` 同时投影为原有的 `t:type "Employee"` 属性和
  `rdf:type t:Employee`。标准的 `sh:targetClass` 和 `sh:class` 因此可以
  选择和检查带类型的节点。原有 SPARQL 查询和 `sh:targetSubjectsOf` 仍可
  使用 `t:type`。仅在显式调用时执行验证。

  ```turtle
  t:EmployeeShape a sh:NodeShape ;
    sh:targetClass t:Employee ;
    sh:property [ sh:path t:employeeId ; sh:minCount 1 ] .
  ```
- **OWL-RL**（`[owl]`）：声明特性，然后把推出来的东西物化下来。推理是
  *物化，不是魔法*：推导出的事实会落进 YAML 并打上 `inferred: true`，
  在 diff 里可以评审。只是想要临时的传递闭包的话，SPARQL 的属性路径
  （`t:INHERITS+`）根本不需要 OWL。

## 标准 RDF 交换

YAML 仍是可编辑的数据库，HTML 工作台的行为不变。可以导入标准 RDF 的
Turtle（`.ttl`）、N-Triples（`.nt`）和 JSON-LD（`.jsonld`），并导出 Turtle
及 JSON-LD。往返保证的是**RDF 图同构**，包括 IRI、空白节点、数据类型和语言
标签字面量；空白节点标签和三元组顺序不作为身份。

```bash
trikedb import graph.yaml source.ttl --shapes shapes.ttl --base https://example.org/kg/
trikedb turtle graph.yaml --base https://example.org/kg/ > graph.ttl
trikedb jsonld graph.yaml --base https://example.org/kg/ > graph.jsonld
trikedb r2rml-turtle graph.yaml product-catalog-mapping > mapping.ttl
trikedb validate graph.yaml shapes.ttl --base https://example.org/kg/
```

为原生名称选定一个稳定的 base IRI，并在导出、SPARQL 和 SHACL 中保持一致。
默认 `urn:trikedb:` 为兼容性保留；导入的绝对 IRI 通过 `rdf_terms` 保持身份。
字符串节点 `type` 同时映射成 `t:type` 与 `rdf:type`；节点属性映射成 RDF
字面量，带属性的边映射成 RDF reification。`--shapes` 在保存前验证整个候选
图，需要可选的 `[shacl]` 依赖。导入 JSON-LD 时拒绝外部 `@context`，避免
隐式网络请求。

从 RDF 重新导入不会恢复 TrikeDB 的编辑结构：本体声明、可编辑节点属性和
边属性会成为普通 RDF 事实。原生编辑与审阅仍应保留 YAML。命名 RDF 图不在
此单图格式的范围内。

## 你必须写 YAML 吗？

不必。YAML 是*存储*格式，不是写入界面 —— 它是这张图被记下来的样子，
之所以选它，是为了让人能读懂 diff。没有任何地方要求你亲手敲它。
下面每一条写入路径都走同一个核心、受同一套本体检查、产出同一份文档：

| 写入路径 | 什么时候用 |
|---|---|
| `db.add(s, p, o, **attrs)` | Python —— 脚本、notebook、ETL |
| `trikedb add FILE S P O -a k=v` | 从 shell 或 Makefile 里写一条事实 |
| `trikedb import FILE data.csv` | 事实已经在表格、TSV 或 Markdown 表里了 |
| `db.sparql("INSERT DATA {...}")` | 你用 SPARQL 思考，或者你正从某个三元组库迁过来 |
| MCP `add_triple` / `set_node` | 由 agent 来写 —— 最常见的情况 |
| `db.infer(apply=True)` | 让 OWL-RL 把已经能推出来的东西物化掉 |
| 手工编辑 YAML | 评审或订正一张小图；文本编辑器是一个正当的客户端 |

本体守卫对它们一视同仁，所以"agent 写的"和"人写的"不可能在词表上分叉。
这正是"在写入边界上摆一份受控述语清单"而不是"事后跑个 linter"的意义所在。

### 浏览器编辑

要试用图谱浏览器和带 YAML 审核的编辑器，请看
[`examples/review_app/`](../examples/review_app/)。它将修改保留为草稿，并在可选创建
Pull Request 前预览 YAML 和 Markdown 差异。这是示例应用，不是库内置的写入 API。

## HTML 工作台输出到哪里

工作台是图的一次*渲染*，不是图的一部分。图存在哪里，从来不决定页面去哪里：

```bash
trike ui generate graph.yaml                      # -> graph.html，就在它旁边
trike ui generate s3://bucket/kg/graph.yaml       # -> 工作目录下的 graph.html
trike ui generate graph.yaml -o docs/index.html   # 或者明确指定写到哪
trike ui generate graph.yaml -o s3://site/kg.html # 直接发布到一个 bucket
```

远程的图默认渲染到工作目录，用图的名字命名，因为一个 URL 旁边没有兄弟文件
可以摆。`-o` 接受本地路径或对象 URL。它不接受数仓 URL —— 那里的一行装的是
一张图，把一个页面写进去，等于把图换成加载器读不懂的标记。

这个页面是单文件、依赖 CDN 的（一个文件，没有构建步骤，没有服务器），
所以"发布"它无非就是把它放到某个地方：提交给 GitHub Pages、推到一个 bucket，
或者贴到一张工单上。`trikedb check --html PATH_OR_URL` 会把页面里内嵌的
内容哈希和图比对，页面过期就失败，正是这一点让"把生成出来的视图放进版本
控制"变得安全。

## 让一张在长大的图保持健康

```mermaid
flowchart LR
    E("write<br/>agent · CLI · API · import") --> G("trike ui generate<br/>regenerate view")
    G --> C("trikedb check<br/>parse + freshness")
    C --> A("trikedb audit<br/>dupes · collisions · orphans")
    A -->|clean| PR("commit / PR — or the graph's own history")
    A -->|"findings (--json)"| LLM("hand the report to an agent<br/>merge proposals as a PR")
```

`audit` 的发现项：`duplicate-triple` 和 `link-contradicts-declaration`
是 error（退出码 1）；`name-collision`、`similar-facts`、`orphan-node`、
`unused-predicate`、`unchecked-link` 和 `event-written-on-node` 是 warning。
事件是整体比对的：只有当每一个属性都相同时 —— 同样的时间、同样的行为者、
同样的状态 —— 两个事件才算重复。两天里读起来一样的两个动作，或者同一瞬间
落地却做了不同事情的两个动作，是发生过的两件事，不是同一条事实写了两遍。
这才是日志该干的活。

`audit` 刻意是确定性的；超出它启发式范围的语义近重复，是 agent 的活儿，
而本体守卫负责让 agent 写下的任何东西都留在你的词表之内。

**评审这一步怎么做，取决于图存在哪里**，而这值得在挑后端之前先想清楚：

- **git 里的一个文件** —— 最初的那个故事，至今仍然是最有力的一个。
  每次变更都是一份可评审的 diff；`audit` 和 `check` 跑在 CI 里；
  历史和 blame 白送。只要图小到能评审、写入者又不多，就选这个。
- **对象存储或数仓里的图** —— 没有 pull request。写入立刻落地，所以评审
  必须挪到别处去：写入边界上的本体守卫（这正是它存在的理由）、
  按计划而不是按每次变更跑的 `audit`，以及后端自己的历史 —— S3 的对象版本，
  或者数仓的 time travel 和 `updated_at` 列。agent 一起编辑一张共享图，
  正是这一条针对的情况。
- **两者都要，而且是有意的** —— 有些团队把经过评审的图放在 git 里，
  让 agent 去写另一张共享图，再用一个 workspace 文件把两者 union 起来。
  策展和积累各自分开，谁也不挡谁。

无论选哪个，这个循环的形状都一样：写、重新生成视图、check、audit、
针对发现项行动。变的只是最后那道关卡。

## Extras

| Extra | 增加什么 | 依赖 |
|---|---|---|
| *(核心)* | 除 ↓ 以外上面说的一切 | PyYAML, rdflib, pyoxigraph |
| `[mcp]` | `trikedb mcp`（stdio） | mcp >=1.30,<2 |
| `[serve]` | `trikedb serve` | mcp, uvicorn, starlette |
| `[oauth]` | `trikedb serve --oauth-issuer` | mcp, pyjwt[crypto] |
| `[remote]` | `s3://` 等 | fsspec, s3fs；gs:// 再加 gcsfs |
| `[snowflake]` | R2RML 虚拟读取连接器 | snowflake-connector-python |
| `[bigquery]` | R2RML 虚拟读取连接器 | google-cloud-bigquery |
| `[shacl]` | `validate` | pyshacl |
| `[owl]` | `declare` / `infer` | owlrl |
| `[semantic]` | `search`（嵌入，多语言，不需要 torch） | model2vec, numpy —— **首次使用会下载约 1 GB**，见上面的「嵌入模型」 |
| `[networkx]` | `to_networkx`（属性图投影） | networkx |
| `[oxigraph]` | 什么都不加 —— pyoxigraph 本来就是核心依赖 | pyoxigraph |

## RDF 词项表示

`rdf_terms` 是一个保留的三元组字段（也是 `add` 的关键字），不是边属性。它把 `s`/`p`/`o` 映射到一个带 `kind` 的 spec：`iri`、`bnode` 或 `literal`。只有宾语可以是字面量；述语必须是 IRI。可选的 `value` 提供完整的 RDF 词法值，否则就用 s/p/o 的文本。字面量 spec 可以设 `language` 或绝对的 `datatype`，但不能同时设。字面量可以为空。一个没有 value 的显式 IRI 使用常规的 base/name 转义。类型元数据用来区分词法上原本完全相同的三元组。

```python
db.add("a", "P", "New York", rdf_terms={"o": {"kind": "iri"}})
db.add("a", "P", "hello", rdf_terms={"o": {"kind": "literal", "language": "en"}})
db.update('INSERT DATA {t:a t:P "42"^^<http://www.w3.org/2001/XMLSchema#integer>}')
```

NetworkX 的边 key 通常用述语；否则会相撞的 RDF 词项会拿到一个互不相同的元组 key。用户自己的 `label` 会覆盖显示标签，用户自己的 `key` 仍然保留为属性。NetworkX 和模式查询按词法文本来识别端点，所以文本完全相同的一个 IRI 和一个字面量，并不是两个不同的属性图节点。RDF 导出会保留这个区别。
