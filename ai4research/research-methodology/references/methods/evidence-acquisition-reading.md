# 证据获取与阅读（Evidence Acquisition & Reading）

先写清需要材料回答的问题。筛选相关性可读真实摘要；要判断两个定理的适用范围是否互相包含，就应读命题、定义、证明依赖和必要的 Supplement。按问题自主选择和获取决定性材料，不等待逐篇批准；只读摘要、只读指定论文或指定段落时止于该范围。有长期价值但暂不需细读的论文可以只 Select。[核心入口](../../SKILL.md)说明业务作用域和工具权限，[文献研究](literature-research.md)负责发现与 Workspace 筛选。

## 识别作品和实际版本

核对题名、作者、可靠直接标识和版本。原生预印本可先建立 Paper。确认是同一研究的正式出版版本后，沿用该 Paper UUID，并以正式记录作为主要书目。会议论文与独立的扩展期刊论文各有自己的 Paper。若正式与预印本双方已各有 UUID，保留两份记录，核查冲突。两个版本是否提供独立的科学证据还取决于其方法、数据和实际结果。

按需用 `research_read` 的 `paper` scope，指定 `repository_id`、`paper_id`，用 `fields: ["relations", "dates"]` 核对已保存的版本关系和日期证据。可靠关系来自原生版本证据，例如 Crossref 的明确预印本关系或预印本登记的发表 DOI。无互指 ID 的会议论文也可由交叉证据确认，前提是原生预印本明确给出会议及年份，规范化题名与完整有序作者在官方论文集中唯一精确匹配，正式记录有可核验的出版标识且证据一致。对无 DOI 的 PMLR 记录，用 `provider: pmlr`、`namespace: pmlr` 按完整卷内标识或论文出版页 URL 做 Exact Lookup。按 Query Guide 查未确认的正式或预印本线索，重读已保存的关系及主要书目。

`first_public_at` 取已确认版本中合格的最早公开日期。正式发表证据和合格的原生预印本 v1 日期均可贡献该值。各项日期保留原始精度。arXiv v1 的提交/处理日期可作为注明口径的公开时间代理。若可靠后续修订日期明确早于 v1，则排除该 v1 日期，重看其他合格证据。无合格依据时留未知。另列对判断有用的 Received、Accepted、在线发表、卷期和实质修订。区分作者自报在审或修回与正式录用。投稿、注册 DOI、数据库收录或主页年份不能代替首公开日期，也不能倒推出构思时间。

分别核对主要书目、取得的原件和实际阅读的版次。书目已采用正式记录时，当前 Body 或其 processed 仍可能对应预印本。比如正式稿引用“定理 2”，公开稿重排编号，应按命题和假设对齐，记录所读版本的节号及有待核查的差异。接受稿、勘误、撤回及后续实验若改变判断，修订相应主张。材料版本未核实时保持未知。

## 选择原件与补全

1. 读已有 Paper 的 `paper.materials`，按需翻页核查原件、处理结果及任务。先复用与研究目的相符的原件或适用的 processed。不确定时核查文件实际标识、页首版次和内容。对授权位置中尚未入库的文件确认这些事实后，再决定是否受管保存。
2. 对 Staging 的缺项按需 Exact Lookup。首次成功 Select 后，Allfold 会按合格标识及关系开展 API Completion，并根据新证据追加查询。仍缺摘要且有适用网页入口时可继续 Web Completion。已有 Body 的 Paper 也可继续补全书目、日期及版本证据。读 `completion` 核对任务和终态，再读 `paper` 看实际保存的字段。摘要缺失或截断时保留该事实。
3. 具备可靠身份、摘要和相应资格时可首次获取 Body。Supplement 合乎自身准入即可取得。预印本书目 Promotion 为正式版后，或首次 Select 就确认两种版本并采用正式书目时，Allfold 可为该正式版本自动获取一次 Body。只有已核实的正式版来源或同版镜像能完成此次自动获取。先跟进该 Paper 的现有任务，回读材料确认取到的版本。
4. 取得失败时按[访问协调](#访问协调)查看原任务，再查由出版社或合法公开仓储提供的同一版本原件。核对实际版本后按 Handoff 导入。自动正式获取失败或取消时，可以继续使用原已关联的预印本及仍适用的 processed。正式原件暂不可得时，可读取可靠关联的预印本，论断限定于实际读取的版本。
5. 在正文脚注、附录说明、Code/Data Availability、引用或项目主页按需追查决定性材料。例如命题只在 Supplement 证明，则先拿该补充证明；经验增益若依赖特殊预处理，则定位实际配置、代码及其版本。先确认归属与作用，同一已关联文件不重复导入。合法公开的指定 Supplement URL 可以受管下载；机构权限文件通过正常入口和获准交互取得后导入。公开 Supplement 传输不继承机构认证。缺少合法访问或宿主能力时记录哪一条主张仍无法核实。

重查已有关系或缺项时，从 `completion` 的 `lookup_targets` 选择需要重查的条目，每项保留 `provider`、`namespace`、`identifier` 和 `capability`。调用 `research_complete_metadata`，传 `operation: api` 与非空 `refresh_targets`。确需重查全部 API 目标时改用 `refresh: true`。确需网页补全时用 `operation: web`。已结束且可重试的补全任务用 `research_retry_completion`，传刚核对的 `task_id`。

## 受管下载、交付与修复

从 Paper Read 获取当前身份，在 `research_acquire_material` 的 `target` 指定 repository_id、paper_id。选择 `request.kind`（body / supplement）和 `operation`（download / import），按实情使用 `mode`。

| 当前事实 | 操作及核对 |
| --- | --- |
| 正文从未成功关联 | 用 `initial`（默认）。Body Download 按保存的 Paper 与目标版本解析合格来源。本地原件用 Import。一次 `initial` 失败后仍适用此模式。 |
| 已有关联，原件经详情或 Locate 确认缺失 | 用 `repair`，指向原 Body 或具体 Supplement。 |
| 可用原件确需替换且有相应授权 | 对当前 Body 或选定 Supplement 用 `replace`。版本未知的 Body 先核查详情，再决定是否显式替换。 |
| 新 Supplement | 用 `download` 传明确选择的合法公开 `url`，或用 `import` 交付已取得的本地 PDF 或其他合格文件。 |

`repair` 和 `replace` 都从 `paper.materials.items` 取本次观察的 `material_id` 和 `original_task_id`，分别传为 `expected_material_id` 和 `expected_original_task_id`。Supplement Replace 可用公开 URL 或受管 Handoff。成功后继续使用该材料 ID，并重新 Read/Locate 核查新原件和适用的处理结果。失败或取消时保留原件关联。

Import 先向 `research_material_handoff` 传目标 Paper，使用具备本地文件能力的宿主，在返回的专用 path 交付一份独立 inode、仅所有者可读写的普通文件副本。不要放入链接或原文件路径。随后对同一 Paper 调 `research_acquire_material`，指定 import、kind 和返回的 handoff_id；已知时才填写副本实际 source_version。临时文件和 accepted 回执分别只表示已交付、已受理，跟进 task_id 和 attempt，回读材料确认永久关联。不要直接写 Repository 目录、调用内部 ElectronBridge 或向未经授权的第三方重新上传受限全文。

## 访问协调

Access Read、Prepare、WoS、Web Completion、Body 各有自己的状态。让 Allfold 负责正常入口、共享 Session、验证与资源调度；根据实际证据决定何时需要人工操作。

- **先判资格。** `research_read` 的 `{"request":{"scope":"access"}}` 查看已保存的 Service 和 Prepare 状态，无须 Repository 或活动 Workspace。查一篇正式 Paper 的资格时加 repository_id、paper_id，核对 paper.assignment、service_id / service_ids 和返回的服务。unassigned 或 No Service 表示没有相应分配，不能推定开放获取；ambiguous 不任意选映射。显示为同一来源也不扩大订阅权限。
- **按依赖准备。** 少量、公开或 Direct 可先按需访问。多篇依赖某些机构入口时，核实资格、去重，在确有收益时用 `research_prepare_access` 传明确的已保存 CARSI/Direct service_ids。Direct 无需先 Visit。Opened 仅表示准备时观察到了目标。已有运行中的 Prepare 跟进原 workflow_id 和 Service task，不为点亮所有状态重发。Prepare 的取消在 Settings → Access；WoS 等用各自的任务契约。其他 API 搜索、已取材料阅读可并行继续。
- **人工处理后回原任务。** 对齐 Access Read 中每个 Service 的 workflow_id、task_id、page_id、等待事实；WoS 查原 search_id，Web Completion 查 `completion`，Body 查 `paper.materials.tasks`。waiting_for_user 可出现在自动验证期间，不证明 Solver 失败。持续阻塞时指明对应页面，让用户在正常 Allfold Browser 完成登录或验证，不收集密码、Cookie 或验证码。无宿主后台能力时请用户处理后回复，下次交互再读；收到反馈也先回读原任务、原页面与业务结果。
- **解释失败。** 将 Body 的 task_id 和 attempt 对齐，查看 source_observations、recovery、terminal_status、terminal_reason、release_state 和已保存的失败详情。单个来源失败仍可能换到另一来源；no-pdf-candidates 表示本次候选链耗尽，合法公开原件仍可另查。空数组表示本 attempt 没捕获到该类事实，null 表示不可用/已清理/不适用。观察可随重启、清理、新 attempt 失效；终态与资源释放各核各的。排队或等待不等于超时，对取消尊重原决定。只有确认原任务已结束、有关资源已释放，且有恢复依据（如入口恢复或新线索）时才重新提交；pending、unconfirmed、unknown 无法证明已释放。不能单凭错误码断定根因。
- **页面所有权。** 常规状态/准备使用结构化工具。确需额外网页材料或合法访问辅助并已取得任务所需授权时，才用宿主 Browser/Computer Use 操作可导航的普通用户页面、原生保存文件。先核对目标窗口、页面及控制权；受管、busy 或用户正在操作的页面交回原所有者，不能抢导航。按真实人工交接继续，没有额外 Browser MCP 或唤醒义务。

## 从原件到可定位的科学证据

Body 与 PDF Supplement 成功关联后自动处理，非 PDF Supplement 保留原件。处理失败时仍可读已成功关联的 PDF。列表报告已保存的可用性。核查实际文件时，从 `paper.materials.items` 对齐 `material_id` 与 `original_task_id`。原件的 `available` 与处理结果的 `processing.result_available` 中，`true` 表示可读，`false` 表示缺失或尚无处理结果，`null` 表示无法安全核查。原件版本取 `source_version`，处理结果版本取 `processing.result_source_version`。版本未知或尚无处理结果时，相应版本字段为 `null`。

用 `research_locate_material` 定位 `original` 或 `processed`。定位处理结果时，将观察到的 `processing.result_id` 作为 `result_id`。`status` 为 `available` 时返回可用的本地路径，为 `missing` 时表示缺失，为 `uncheckable` 时表示无法安全核查。核对返回的 `original_task_id`、对应文件的 `source_version` 及已关联处理结果的 `result_id`。实际阅读依赖宿主的本地文件访问能力。

processed 结果的 document.md、assets/ 和 pages.json 是一组。按 Markdown 中的相对引用读公式、表格或插图 PNG；pages.json 的 page、start_line、end_line 都从 1 起，行范围含两端。将决定性公式核回原始 PDF 对应页，尤其是负号、上下标、量词、图例或未提取的表格。转换 succeeded 也可能有无可读文本等警告；原页仍可能可读。不把提取损坏或缺失误判成作者出错或未报告。

同一原件重转时，仍适用的上次成功结果可继续读；即使原件确认缺失，也可单独 Locate 仍适用的派生结果。Repair/Replace 或新结果发布后重新 Read/Locate，旧路径不指向新内容。仅因有依据且影响科研阅读时，用 `research_process_material` 传 material_id 与所观察的 `processing.task_id` 重试/重转。必要时用 `research_cancel_paper_task` 对齐目标与 task_id，获取任务带 attempt，处理任务带 material_id。无需默认 OCR 或第二套转换。

阅读深度由当前判断决定。只读摘要时核实来源、完整性和截断情况；摘要只在 PDF 中，也可只读摘要区。解释方法要读相关定义、假设、公式或算法上下文；判断理论覆盖要读完整命题、证明、依赖引理和必要附录；判断实证主张则核数据、设计、比较基线、指标、图表及确实相关的配置和代码，区分静态阅读与实际复现。为影响结论的主张留下“实际版本与位置—证据支持到哪一步—哪一步仍缺材料”。仅书目、完整摘要、正文局部及已完成的通篇阅读各不相同；主文、附录、代码分别说明。已定位、已下载、已转换、已分派都不能代替亲自或可追溯地核查。证据已经支持本轮判断即可结束；只读到摘要时，保留作者报告和初步相关性，实质重复、理论正确性与方法替代仍待核实。
