# 证据获取与阅读（Evidence Acquisition & Reading）

先写清需要材料回答的问题。筛选相关性可读真实摘要；要判断两个定理的适用范围是否互相包含，就应读命题、定义、证明依赖和必要的 Supplement。按问题自主选择和获取决定性材料，不等待逐篇批准；只读摘要、只读指定论文或指定段落时止于该范围。有长期价值但暂不需细读的论文可以只 Select。[核心入口](../../SKILL.md)说明业务作用域和工具权限，[文献研究](literature-research.md)负责发现与 Workspace 筛选。

## 识别作品和实际版本

核对题名、作者、可靠直接标识和可辨的版本信息。正式论文与其独立预印本各有 Paper、书目、摘要、成员、Body 与 Supplement；同一原生预印本家族的修订共用一个 Paper。题名相似、同组作者或普通引用可以帮助查找，不能合并身份。跨库的直接别名、两个 Paper 的版本关系，以及两个报告是否提供独立证据，要分别判断。

对保存的 Paper 用 `research_read` 的 `scope: paper`、`repository_id`、`paper_id`，按需取 `fields: ["relations", "dates"]`。在 `paper.metadata.version_relations` 核对对端角色 `relation`、标识 `namespace`/`identifier` 和已解析的 `paper_id`。Crossref 明确的 has-preprint/is-preprint-of、原生预印本登记的发表 DOI、Europe PMC 明确的版本关系，或可靠正式 OpenAlex Work 中明确指向原生预印本的 Location，任一项合格的关系即可。`paper_id: null` 表示对端尚未解析：对端可能未保存，也可能是直接身份冲突、角色或平台不匹配。Read 不创建对端。确需该版本时，用 Query Guide 的 `exact` 表把返回的标识映射为查询参数。例如关系的 `namespace` 为 `biorxiv` 或 `medrxiv`、`identifier` 为 DOI 时，选相应平台作 `provider`，查询填 `namespace: doi`，把 DOI 放入 `identifiers`。回读核对直接身份、平台和角色，再决定是否 Select。关系本身不创建成员、材料或保留引用，也不允许用一个版本覆盖另一个。

`first_public_at` 是当前可靠证据支持的最早首次公开日期。正式发表证据和预印本自身合格的原生 v1 日期均可作贡献；要采用另一 Paper 的日期，须有合格的明确版本关系。各项日期保留原始精度。arXiv v1 的提交/处理日期可作为注明口径的公开时间代理；若可靠后续修订日期明确早于 v1，则排除该 v1 日期，重看其他合格证据。无合格依据时留未知。另列对判断有用的 Received、Accepted、在线发表、卷期和实质修订；区分作者自报在审/修回与正式录用。投稿、注册 DOI、数据库收录或主页年份不能代替首公开日期，也不能倒推出构思时间。

元数据的最新版、实际取得的文件及实际读到的版次分别确认。比如正式稿引用“定理 2”，公开稿重排编号，应按命题内容和假设逐项对齐，标出所读版本的节号以及与发表版尚待核查的差异。接受稿、勘误、撤回及后续实验若改变判断，修订相应主张；从合法仓储取得同一发表版原件仍归正式 Paper。不得将独立预印本挂为正式版 Body 或 Supplement。

## 选择原件与补全

1. 读正式 Paper 的 `paper.materials`，按需翻页，核查原件、处理结果、正在执行或已结束的任务。先复用合适的已有材料；在授权的材料位置定向核查尚未入库的文件，确认身份、版本及科研作用，再决定是否受管保存。文件存在或 URL 可达不说明材料就是所需正文。
2. 共享 Paper 首次成功 Select 时自动启动适用的 API Completion，随后若仍缺摘要再自动 Web Completion。Staging 的缺摘要候选可按需 Exact Lookup，其他证据充分也可先 Select；保留缺失或截断状态，不用题名、片段或记忆补写。已有摘要而另需网页元数据时，在未冻结条件下显式 `research_complete_metadata`（api / web）。读 `completion` 核对任务终态，再按需读 `paper` 的相应字段，确认已保存的信息与剩余缺口。可重试的未完成终态为 `partial`、`failed`、`cancelled`、`interrupted`；若仍有科研需要、符合当前授权及未冻结条件，调用 `research_retry_completion` 时使用刚读到的 task_id。用户已决定取消时尊重该决定。
3. 正式 Paper 具备可靠直接身份、摘要及相应资格时，可以开始首次 Body 获取，无需等补全全部结束。Supplement 只需已建立并合乎准入的 Paper，不依赖先有摘要或 Body。尚无合适正文时通常用 Body Download，已在进行则跟进同一任务。
4. 取得失败时用下文[访问协调](#访问协调)判断依据，可查合法公开托管的同版本原件（作者或机构仓储等）。核对文件自身标识、页首版次和实际内容后按 Handoff 导入。若正式原件短期内无从合理获得，可读取可靠关联的独立预印本，单独 Select/保存，正式 Paper 继续保留实际状态，论断限定于可读版本。若目标原本就是预印本，可直接研究该版。
5. 在正文脚注、附录说明、Code/Data Availability、引用或项目主页按需追查决定性材料。例如命题只在 Supplement 证明，则先拿该补充证明；经验增益若依赖特殊预处理，则定位实际配置、代码及其版本。先确认归属与作用，同一已关联文件不重复导入。合法公开的指定 Supplement URL 可以受管下载；机构权限文件通过正常入口和获准交互取得后导入。公开 Supplement 传输不继承机构认证。缺少合法访问或宿主能力时记录哪一条主张仍无法核实。

首次 Body 成功保存且关联后，普通书目及补全写入冻结；日后文件缺失、Repair、Replace、Supplement 或转换失败均不解冻。对于已冻结 Paper，只有符合写入资格的 Search（含 Exact Lookup）能补充可靠直接别名。单独 Select 不写入新别名。三者均可补充独立合格的明确版本关系、首版日期和更早 First Public。后续修订日期用于判断新 v1 资格，冻结后单独观察的修订事实仍属临时。普通书目、摘要、发表日期和一般关系不能借此改写。主动 Citation/Related Search 的结果归当前研究主题，不反写种子普通关系。

## 受管下载、交付与修复

从 Paper Read 获取当前身份，在 `research_acquire_material` 的 `target` 指定 repository_id、paper_id。选择 `request.kind`（body / supplement）和 `operation`（download / import），按实情使用 `mode`。

| 当前事实 | 操作及核对 |
| --- | --- |
| 正文从未成功关联 | 用 initial（默认）。Body Download 按已保存 Paper 身份解析，不接受调用者指定的 Body URL；有合格本地原件则 Import。一次 initial 失败后仍属于 initial。 |
| 已有成功关联，原件经确认缺失 | 用 repair，Body 或相应 Supplement 维持原 material_id。权限不足、路径不安全、某个任务失败或可用性未知，均不能证明文件已缺失。 |
| 可用正文确需替换且有相应授权 | Body 用 replace。repair/replace 均从该次 Read 传入 expected_material_id 和 expected_original_task_id（即所观测原件的 original_task_id）。状态已变则重读。 |
| 新 Supplement | download 只接受明确选择的合法公开 URL；或 import 已取得的本地 PDF 或其他合格文件。缺失后 repair 指向原 Supplement。 |

Import 先向 `research_material_handoff` 传目标 Paper，使用具备本地文件能力的宿主，在返回的专用 path 交付一份独立 inode、仅所有者可读写的普通文件副本。不要放入链接或原文件路径。随后对同一 Paper 调 `research_acquire_material`，指定 import、kind 和返回的 handoff_id；已知时才填写副本实际 source_version。临时文件和 accepted 回执分别只表示已交付、已受理，跟进 task_id 和 attempt，回读材料确认永久关联。不要直接写 Repository 目录、调用内部 ElectronBridge 或向未经授权的第三方重新上传受限全文。

## 访问协调

Access Read、Prepare、WoS、Web Completion、Body 各有自己的状态。让 Allfold 负责正常入口、共享 Session、验证与资源调度；根据实际证据决定何时需要人工操作。

- **先判资格。** `research_read` 的 `{"request":{"scope":"access"}}` 查看已保存的 Service 和 Prepare 状态，无须 Repository 或活动 Workspace。查一篇正式 Paper 的资格时加 repository_id、paper_id，核对 paper.assignment、service_id / service_ids 和返回的服务。unassigned 或 No Service 表示没有相应分配，不能推定开放获取；ambiguous 不任意选映射。显示为同一来源也不扩大订阅权限。
- **按依赖准备。** 少量、公开或 Direct 可先按需访问。多篇依赖某些机构入口时，核实资格、去重，在确有收益时用 `research_prepare_access` 传明确的已保存 CARSI/Direct service_ids。Direct 无需先 Visit。Opened 仅表示准备时观察到了目标。已有运行中的 Prepare 跟进原 workflow_id 和 Service task，不为点亮所有状态重发。Prepare 的取消在 Settings → Access；WoS 等用各自的任务契约。其他 API 搜索、已取材料阅读可并行继续。
- **人工处理后回原任务。** 对齐 Access Read 中每个 Service 的 workflow_id、task_id、page_id、等待事实；WoS 查原 search_id，Web Completion 查 `completion`，Body 查 `paper.materials.tasks`。waiting_for_user 可出现在自动验证期间，不证明 Solver 失败。持续阻塞时指明对应页面，让用户在正常 Allfold Browser 完成登录或验证，不收集密码、Cookie 或验证码。无宿主后台能力时请用户处理后回复，下次交互再读；收到反馈也先回读原任务、原页面与业务结果。
- **解释失败。** 将 Body 的 task_id 和 attempt 对齐，查看 source_observations、recovery、terminal_status、terminal_reason、release_state 和已保存的失败详情。单个来源失败仍可能换到另一来源；no-pdf-candidates 表示本次候选链耗尽，合法公开原件仍可另查。空数组表示本 attempt 没捕获到该类事实，null 表示不可用/已清理/不适用。观察可随重启、清理、新 attempt 失效；终态与资源释放各核各的。排队或等待不等于超时，对取消尊重原决定。只有确认原任务已结束、有关资源已释放，且有恢复依据（如入口恢复或新线索）时才重新提交；pending、unconfirmed、unknown 无法证明已释放。不能单凭错误码断定根因。
- **页面所有权。** 常规状态/准备使用结构化工具。确需额外网页材料或合法访问辅助并已取得任务所需授权时，才用宿主 Browser/Computer Use 操作可导航的普通用户页面、原生保存文件。先核对目标窗口、页面及控制权；受管、busy 或用户正在操作的页面交回原所有者，不能抢导航。按真实人工交接继续，没有额外 Browser MCP 或唤醒义务。

## 从原件到可定位的科学证据

Body 与 PDF Supplement 成功关联后自动处理；非 PDF Supplement 保留原件。普通 Read、重复发现和主题切换不触发转换。处理失败不撤销获取成功或普通元数据冻结。按 `paper.materials.items` 对齐 material_id、original_task_id、processing 及可用性。用 `research_locate_material` 定位 original，或选 processed 并传所需的 `processing.result_id`。MCP 返回本地位置；只有宿主能实际访问并读取该文件时才能核查内容。

processed 结果的 document.md、assets/ 和 pages.json 是一组。按 Markdown 中的相对引用读公式、表格或插图 PNG；pages.json 的 page、start_line、end_line 都从 1 起，行范围含两端。将决定性公式核回原始 PDF 对应页，尤其是负号、上下标、量词、图例或未提取的表格。转换 succeeded 也可能有无可读文本等警告；原页仍可能可读。不把提取损坏或缺失误判成作者出错或未报告。

同一原件重转时，仍适用的上次成功结果可继续读；即使原件确认缺失，也可单独 Locate 仍适用的派生结果。Repair/Replace 或新结果发布后重新 Read/Locate，旧路径不指向新内容。仅因有依据且影响科研阅读时，用 `research_process_material` 传 material_id 与所观察的 `processing.task_id` 重试/重转。必要时用 `research_cancel_paper_task` 对齐目标与 task_id，获取任务带 attempt，处理任务带 material_id。无需默认 OCR 或第二套转换。

阅读深度由当前判断决定。只读摘要时核实来源、完整性和截断情况；摘要只在 PDF 中，也可只读摘要区。解释方法要读相关定义、假设、公式或算法上下文；判断理论覆盖要读完整命题、证明、依赖引理和必要附录；判断实证主张则核数据、设计、比较基线、指标、图表及确实相关的配置和代码，区分静态阅读与实际复现。为影响结论的主张留下“实际版本与位置—证据支持到哪一步—哪一步仍缺材料”。仅书目、完整摘要、正文局部及已完成的通篇阅读各不相同；主文、附录、代码分别说明。已定位、已下载、已转换、已分派都不能代替亲自或可追溯地核查。证据已经支持本轮判断即可结束；只读到摘要时，保留作者报告和初步相关性，实质重复、理论正确性与方法替代仍待核实。
