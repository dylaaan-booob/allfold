# 文献研究（Literature Research）

从一个会影响研究决定的问题出发。例如，寻找“只观察到混合总体时，哪种额外信息能识别混合比例”的工作，先区分可取得的样本、潜在成分、目标量和可放宽的假设。以此选择查询、种子和阅读材料。只问一篇论文中的公式时，可以直接[读取指定证据](evidence-acquisition-reading.md)。前沿、查新或作者路线变化需要[前沿追踪](frontier-tracking.md)。

## 确定哪些材料可以纳入

- **unrestricted** 表示用户没有附加期刊或会议名单限制，仍须服从主题、时间、工具实际覆盖和用户的资源约束。
- **focus** 先查、先读指定来源。保留能够改变判断的外部近邻、反例及预印本，并指出它补上了什么。优先顺序不衡量论文质量。
- **strict** 只纳入已核实符合范围的工作及明确例外。作者向名单期刊投稿、论文出现在开放评审平台，都不足以证明正式归属。名单内工作的关联预印本可用作阅读证据，标出版本和实际读到的内容。归给正式版的结论须由该版支持。范围外的预印本须有明确例外才纳入。来源未确认的候选留待核对。

接受用户的自然语言、已有名单或指定文献。明确指定分析的材料按当前请求处理，来源限制约束额外发现。确认的是哪种期刊、哪个会议系列和届次、主会或 workshop/track、录用或投稿；用可核实的 ISSN/eISSN、Source ID、正式 proceedings 和录用信息消歧。平台、出版商、访问服务、相似刊名及仓储 URL 都不证明归属。筛选条件受支持时先在服务端限定，再核对实际来源；仅能广泛查询时，以最少书目信息核对身份再纳入。名单暂不可用时处理明确的部分和指定论文，保留范围缺口，不默认解限。名单变动只重评受影响的材料与覆盖。

## 用试查修订问题

按认识困难选择切面。Core Topic 定位直接结果；Mechanisms and Theories 追查成立的原因及假设；Methods and Designs 比较信息与研究设计；Recent Frontier 查新结果及实质修订；Contested Terrain 查失败、反例和相反解释。选取能区分候选解释的切面即可。

1. **Vocabulary Expansion** 从研究对象的规范词、自由词、缩写和异名出发。**Conceptual Expansion** 改变抽象层次，例如把某类标签偏移模型与一般混合分布识别问题对照。按概念组织词汇，逐库考虑运算符、短语、字段及默认范围。数据库主题标签只用来定位候选，不当作数学定义。不要硬把所有词组译成一条布尔式。
2. **Pilot Search** 用适当的 Provider 查询小批记录或 OpenAlex Count、Group By，比较术语频率与实际摘要。换词后数量变大，可能只新增另一学科的同形词。已有种子时看主题查询能否找回，漏掉时检查来源、字段、索引、版本或日期；按 DOI 找到种子只说明身份可寻。两者都不能给出全领域召回率。
3. **Evidence-driven Expansion** 读到决定性线索即可取得必要正文。比如论文摘要都写“可识别”，正文却分别依赖锚点、成分不可约性或参数化密度比。把这些条件与可用数据分开查询，沿证明引用回溯假设出处，再查前向引用里的放宽、反例和纠正。结果仍集中在同一合作圈时，用问题异名和失效情形查其他群体。此类试查可在筛选、阅读全文或修订问题后继续。
4. 保存会影响判断的查询范围、返回状态、截至日期及仍未覆盖的切面。探索性扫描交付的是有范围的认识。若用户要求系统综述，才为它明确检索协议、纳排规则和报告范围。

## 选择 Allfold 查询

先读 `research_read` 的 `query_guide`，按需读 `configured_sources` 查默认期刊、会议系列及预印本类别。每次 `research_search` 的 `target` 指定 Repository 和活动 Workspace，`query` 只选一个 Provider 和一种原生查询。阅览已有结果先用 Read。相同条件再 Search 仍会联系 Provider。工具接入和授权见[核心入口](../../SKILL.md)，机构检索的 Prepare 与等待见[访问协调](evidence-acquisition-reading.md#访问协调)。

| 要解决的问题 | 可采用的查询与判断 |
| --- | --- |
| 一个术语在数据库中如何表示？ | Concept Lookup 用一个 prefix 或一个原生 identifier 查 OpenAlex keyword/topic、MeSH descriptor 或 LCSH subject。 |
| 哪些文章使用这个理论条件？ | Keyword Search 按 Guide 使用原生字段。OpenAlex 适合跨学科试查与词/主题过滤；相同条件下可取 `result: count` 或 `group_by`（如 `group_by: keywords.id`）。截断的分片组不能直接给全局排名。WoS 需选择已保存的 WoS Service；PubMed、Europe PMC 适合生物医学及确实相关的医学统计。引号的匹配字段与语义逐库核对。 |
| 已知可靠标识，如何取回记录？ | Exact Lookup 一次给一个受支持的 namespace 和一批 identifiers，例如 Crossref DOI；不需要主题词，也没有记录 `limit`。 |
| 谁提供论证基础，谁后来检验或挑战它？ | Citation Search 从一项可靠原生身份查 references（后向）或 citations（前向）。OpenCitations Index 提供关系标识，必要时另用 Exact Lookup 取回作品；OpenAlex 另支持 raw_references。 |
| 哪些研究处理了相近问题？ | Related Search 用 OpenAlex Related Works 或 PubMed Similar Articles 找候选。相关性和引用均需回到实际内容核查；可用已保存或排除记录的可靠标识为种子，不因此纳入种子或递归遍历。 |

正式期刊 Keyword 查询省略 `issns` 表示当前 Configured Journals，未配置时范围为空。显式非空列表只限定本次，可含配置外 ISSN。显式空列表产生空范围且不联系 Provider。

检索会议论文时，Keyword 查询用 `provider: openalex`、`scope: conference`，从 `configured_sources` 取已配置会议的 Source ID 填入 `source_ids`。Source ID 限定会议系列，具体论文的出版入口在结果中核对。按实际范围标注查询覆盖，显示上归并的来源不扩大查询或机构资格。

Exact、Citation、Related 不继承默认 ISSN。预印本采用原生条件，保存的 Category 可供参考。arXiv 可按类别、原生表达式和 UTC submittedDate 检索，bioRxiv/medRxiv 用两端齐全的发布日期及可选类别。按研究领域选择，留意不同日期字段。OpenAlex 相应 Works 路由默认 Core Corpus。

Concept Lookup、Count、Group By 直接返回，没有普通 Search ID 或 History 行。普通论文与关系查询返回 `search_id`。据当前决策价值选取相称的 `limit`，正整数限定获取、缺省表示请求全部可访问匹配。Exact 的范围由标识决定。Allfold 管理分批写入、分页、资源及恢复，取消和部分失败后复用已提交批次，必要时按目标和 `search_id` 用 `research_cancel`。只比较同一口径的数据：总匹配、实际取得、可识别、Workspace 新增和原生关系条目各自有意义。WoS 的合格混合字母数字 accession 可作可靠身份，UT 缺失或无效时可由合格 DOI 或 PMID 识别；原始行数含重复、无身份等记录。区分零匹配、无可用、无新增、部分完成、取消和访问/凭据/解析/资源限制。不能从任一错误推出无相关研究。

## 在 Workspace 筛选与接续

接续主题时按需查看 Workspace Note、`search_history` 和必要的 Papers。确需新主题才用 `research_create_workspace`。根据明确的记录任务更新研究问题和可复用术语，操作见[读取与保存研究笔记](knowledge-integration.md#读取与保存研究笔记)。实际查询条件查 Search History。理论模型、待证命题、证明与进度沿用项目研究记录。

| 读取位置 | 基于什么作决定 |
| --- | --- |
| `search` / `search_history` | 对齐具体查询、范围、状态、实际计数和结束原因。 |
| `current_results` / `new_records` | 连同 `search_id` 读取本次可识别命中（可含已有或排除项），或其中当时在该 Workspace 新增的候选。 |
| `staging` / `papers` / `library_papers` | 分别查看临时候选、当前 Workspace 正式成员、Repository 共享 Paper。Staging 不提供长期保留引用，不触发 Metadata Completion。 |
| `paper` | 按需取单篇的书目、摘要、词汇、日期、关系与来源。读取 Staging 用 `workspace_id` 与 `staging_id`。已有 Paper 用 `paper_id`，可查看材料详情。 |
| `relation_facts` | 给定目标与 search_id 读取临时 raw/unresolved 关系，留意 available、truncated、分页及上游覆盖。Reset、Delete、Repository rebind 或重启后可能不可用；Remove 保留当前会话条目。持久 History 计数不等于可重读全部关系。 |

筛选摘要时在 `current_results`、`new_records`、`staging`、`papers` 或 `library_papers` 批量传 `fields: ["abstract"]`。缺失返回 null，命中共享 Paper 的 Staging 使用共享摘要。`library_papers` 可同时用 `source_key` 查看指定来源的 Paper。按决策需要和上下文容量设 `offset`、`limit`。本地 `limit` 正数取一页，省略或 null 从 `offset` 起取全部，按 `next_offset` 继续。它与 Search 的获取量独立。Select/Exclude 会改变当前列表，边读边筛时保留已观察身份，重新读受影响页，防止按旧 offset 跳过候选。

列表用保存的快照报告三项状态。`body_status` 的 `available` 表示已关联且未确认缺失，`missing` 表示已确认缺失，`not_acquired` 表示尚无关联。`processed_available` 表示当前 Body 有适用的已保存处理结果，`note_available` 表示共享 Paper Note 有内容。未匹配 Paper 的候选三项各为 null。进一步核查时再读[材料详情](evidence-acquisition-reading.md#从原件到可定位的科学证据)或[指定笔记](knowledge-integration.md#读取与保存研究笔记)。

由研究者或受托 AI 自主判断候选能提供的定义、结果、证明工具、反例、可替代假设或跨领域联系。通过 `research_screen` 显式指定目标及操作，检查实际回执。

- **select** 的 `records` 逐项给 `staging_id` 或现有 `paper_id`。可用 Library 的 `paper_id` 纳入已有共享 Paper，复用材料和 Paper Note。只有 OpenAlex Work ID 的候选留在 Staging，按 Query Guide 做 OpenAlex Exact Lookup 寻找可核实的正式出版或原生预印本标识。摘要缺失可先保留待定，身份合格且筛选依据充分时可先纳入。身份冲突、已排除或状态变化时回读实际结果。
- **exclude** 用于持续有效的排除，影响本 Workspace 的排除与成员关系，不直接删除共享材料。暂未读或本次噪声可留在 Staging。新证据改变判断时用 **undo_exclusion** 交回 exclusion_ids，解除后另行判断是否 Select。
- **reset_staging** 作用于整个目标 Workspace。分支收束、查询跑偏或问题更换后，主动判断剩余临时内容是否还有用。仍有价值的查询先等其完成，需保留的论文先 Select 并核对回执，未解析的决定性线索先保留。清理会移除已用于研究判断的临时证据时，在研究记录中保留可回查的标识及足以复核判断的出处或内容。确实可以放弃时 Reset 会终止仍在写入的普通 Search，清理 Staging、临时结果及相关缓存。Workspace Note、历史查询执行条件和统计、正式成员、纳入来源和 Exclusions 保留。避免把所有噪声逐条 Exclude，或以删除共享 Paper 代替 Reset。Workspace 的 Remove/Restore、不可逆 Delete 和共享保留引用按应用规则与授权单独处理。

### 定题与转入精读

在已有 Allfold Workspace 中定题后或转入精读前，按当前问题完成一轮筛选和回读。

1. 受托维护记录时，将已确定的研究问题和可复用术语保存到 Workspace Note。
2. 对计划精读或需要长期保留的候选执行 Select。已有持久排除依据的候选执行 Exclude，证据不足的留在 Staging。复用仍有效的筛选结果。
3. 回读发生变动的 Note、Papers 和 Exclusions，核对问题表述和实际精读清单。记录仍待核的关键材料及其影响。

## 中断后的接续

- 回退后仍有证据缺口时，记录已知的 Repository、Workspace、`search_id` 或待查作品身份，以及缺失证据会影响哪项判断。保留已取得的部分结果和回退期间核实的来源、版本及证据位置。
- 收到恢复反馈或观察到恢复迹象时，按已有身份回读。已有 Workspace 时，按需查其中的历史查询、结果和 Papers，或查 `library_papers` 复用共享材料。共享 Paper 上的任务和应用级访问按[访问协调](evidence-acquisition-reading.md#访问协调)回读相应状态。仍需要且正在运行的任务沿原 ID 跟进。中断前尚未提交时，从保留的线索和待解决的缺口继续。
- 本地 Read 成功只核实本地读取。用当前仍需补做的查询或访问确认相应 Provider 或全文入口是否恢复。重试材料任务前核对原任务的终态与资源释放状态。失败条件未变时保留未解决的缺口。

## 结束还是换一路证据

检索策略可以已足够发现相关研究，但核心假设尚未由原文证实，此时应去读关键证明。反过来，主要判断有充分证据，即使仍有未翻页记录也可结束，并写下真实覆盖。每次继续前指出哪种结果会改变当前认识，最有希望在哪取得，成本和权限是否允许。结果只增加例证时停止该分支；同圈层重复、自身查询过窄、付费或访问阻塞都不能当作领域覆盖充分。研究决策仍取决于[候选问题及其证据](research-question-development.md)。

按已知标识取回的结果只核实对应记录。若当前判断仍需要正式发表信息、先行理论或独立反例，按缺口选择来源和查询方式。例如按 DOI 核对正式发表，用学科数据库或引文追查先行理论和反例。对重复收录的同一作品复用证据，保留实际读到的版本及实质内容差异。
