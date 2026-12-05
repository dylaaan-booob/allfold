# 方法来源与许可

本包重新组织自有的 `map-research-field`、`analyze-research-paper`、`develop-research-idea`。领域结构、阅读路线、主张与证据、近邻比较和科研决策保留各自的专业依据；共同检索、来源范围、阅读层次、连续研究和并行分析在正式包内各有一个负责位置。下面的文献和固定版本供维护者追溯设计。研究某项科学主张时，应引用该主张的原始证据及实际版本。

## 科研方法依据

| 研究操作 | 依据与用途 |
|---|---|
| 随理解修订检索问题，利用异名和引文寻找另一研究共同体 | [Bates，berrypicking](https://pages.gseis.ucla.edu/faculty/bates/berrypicking.html)、[Boell 与 Cecez-Kecmanovic，检索与解释](https://aisel.aisnet.org/cais/vol34/iss1/12/)、[Wohlin，引文滚雪球](https://www.wohlin.eu/ease14.pdf)。种子找回和多路径发现都只能说明实际检查过的覆盖。 |
| 评价文献与当前主张的关系，决定何时结束一条调查线 | [RAMESES 条目 8–9](https://doi.org/10.1186/1741-7015-11-21)、[Campbell 证据与缺口图](https://doi.org/10.1002/cl2.1125)、[IOM 第 5 章](https://www.nationalacademies.org/read/12568/chapter/7)。区分证据分布、证据内容及进一步取得信息对决策的价值。 |
| 比较前沿、作者轨迹和研究线 | [arXiv 版本说明](https://info.arxiv.org/help/versions.html)、[Boyack 与 Klavans，文献关系的比较](https://doi.org/10.1002/asi.21419)、[Zeng 等，按作品时间序列分析主题](https://www.nature.com/articles/s41467-019-11401-8)、[Venturini 等，合作与主题变化](https://www.nature.com/articles/s41598-024-51606-6)。版本、团队、观察窗口及关系构造都影响可以作出的解释。 |
| 用可区分的预测检验竞争解释，使问题与路线共同修订 | [Platt，Strong Inference](https://doi.org/10.1126/science.146.3642.347)、[Box，Science and Statistics](https://doi.org/10.1080/01621459.1976.10480949)、[Dorst 与 Cross，问题与方案的共同演化](https://oro.open.ac.uk/3278/1/Creativity_-_coevolution.pdf)。从设计研究借鉴结构时仍需另查当前学科的成立条件。 |
| 分开评价知识价值、原则可行性、投入风险与实际执行结果 | [Alon，选择科学问题](https://doi.org/10.1016/j.molcel.2009.09.013)、[DARPA Heilmeier Catechism](https://www.darpa.mil/about/heilmeier-catechism)、[Si 等，构思与执行](https://arxiv.org/abs/2506.20803)。 |

## 经由原有三个包继承的改编

- K-Dense 的主张和证据关系、竞争预测，以及按问题组织阅读，用于论文评价与验证设计。[claim-evidence matrix](https://github.com/K-Dense-AI/scientific-agent-skills/blob/a25cf9ec00e2745d03f8704acf6f6919694ccd9a/skills/peer-review/assets/claim_evidence_matrix_template.csv) · [prediction-rival matrix](https://github.com/K-Dense-AI/scientific-agent-skills/blob/a25cf9ec00e2745d03f8704acf6f6919694ccd9a/skills/hypothesis-generation/assets/prediction_rival_matrix_template.csv) · [许可](https://github.com/K-Dense-AI/scientific-agent-skills/blob/a25cf9ec00e2745d03f8704acf6f6919694ccd9a/LICENSE.md)
- Orchestra Research 的研究提案来源、证据和决定区分，以及一般化、具体化、横向联系，用于选题与接续工作。[research-manager](https://github.com/Orchestra-Research/AI-Research-SKILLs/blob/773a52944ba4747a18bd4ae9ade53fff041adcbc/22-agent-native-research-artifact/research-manager/SKILL.md) · [许可](https://github.com/Orchestra-Research/AI-Research-SKILLs/blob/773a52944ba4747a18bd4ae9ade53fff041adcbc/LICENSE)
- Nous Research 区分预印本首版、修订版及实际阅读版本。OurResearch 的标识核对机制为优先直接标识、保留不确定匹配提供参考。具体 Paper 关系仍服从 Allfold 的当前契约。[Hermes arXiv](https://github.com/NousResearch/hermes-agent/blob/6059d35108afd0afc2455dbe5e6bdac999933d1e/skills/research/arxiv/SKILL.md) · [许可](https://github.com/NousResearch/hermes-agent/blob/6059d35108afd0afc2455dbe5e6bdac999933d1e/LICENSE) · [Work matcher](https://github.com/ourresearch/openalex-work-matcher/blob/d9cbc936f5ad6e8529fe9bba63048353a6e3e690/matcher/identifiers.py) · [许可](https://github.com/ourresearch/openalex-work-matcher/blob/d9cbc936f5ad6e8529fe9bba63048353a6e3e690/LICENSE)
- SNL-UCSB 的阅读分层与依赖理由用于设计阅读路线。ResearchStudio 的候选版本、近邻核查与局部修订用于 Idea 研判。[阅读分层模板](https://github.com/SNL-UCSB/literature-survey-skill/blob/18475960526bc0f3a64bced026d11ccce97a521b/templates/survey_triage_template.md) · [许可](https://github.com/SNL-UCSB/literature-survey-skill/blob/18475960526bc0f3a64bced026d11ccce97a521b/LICENSE) · [IdeaSpark](https://github.com/microsoft/ResearchStudio/blob/063f10088af49909e1a4a7ea8d29efe19633f34e/ResearchStudio-Idea/skills/idea_spark/SKILL.md) · [许可](https://github.com/microsoft/ResearchStudio/blob/063f10088af49909e1a4a7ea8d29efe19633f34e/LICENSE)

原有包还从 [DeerFlow](https://github.com/bytedance/deer-flow/blob/main/skills/public/systematic-literature-review/SKILL.md) 与 [research-router](https://github.com/openai/plugins/blob/main/plugins/life-science-research/skills/research-router-skill/SKILL.md) 借鉴了集中取证再分工、按证据解决分歧的组织方式，从 [RAMESES 训练材料 §5.1](https://www.phc.ox.ac.uk/files/research/realist_reviews_training_materials.pdf/%40%40download) 借鉴按证据对研究问题的实际贡献决定是否继续，从 [arXiv API 手册](https://info.arxiv.org/help/api/user-manual.html) 核对首版与更新时间口径。这些来源用于解释方法选择，实际查询能力以当前 Allfold 为准。

## 正式初版的设计参考

以下借鉴机制以独立文字实现。各项目的提示词、脚本、运行器和模型均未随包分发。ARS 的固定参考采用 CC BY-NC 4.0；这里仅借鉴按问题扩展检索的思想。未知许可的实现仅作机制参照。链接供核查来源，不代表已运行相应项目或已证明其效果。

| 内容 | 固定参考 |
|---|---|
| 根据研究意图渐进澄清，按依赖选择下一项工作 | [ScholarSeed clarification](https://github.com/alibaba-damo-academy/ScholarSeed/blob/380ee71cf7305b7e8a3e98dc67c0899e790fe4b9/skills/community/academic-research-guidance/references/clarification.md) · [mattpocock wayfinder](https://github.com/mattpocock/skills/blob/fe3b143d813e0d9f0b22531e4e4c5f239745d643/skills/engineering/wayfinder/SKILL.md) |
| 分层扩展、互补研究切面、Pilot Search、选择性全文 | [ARS literature strategist](https://github.com/Imbad0202/academic-research-skills/blob/2adf26d3dd86e79daee0cf2df49b85bb8e5ae7dc/academic-paper/agents/literature_strategist_agent.md#L438-L498) · [Open Scholar](https://github.com/joshzyj/open-scholar-skill/blob/3b416d2e91ac9ce3a95e86e9bd17a21f9551b1c8/.claude/skills/scholar-lit-review/SKILL.md#L380-L455) · [K-Dense Pilot Search](https://github.com/K-Dense-AI/scientific-agent-skills/blob/4c84072e38c381581b8217a314211d24cc20a4d3/skills/literature-review/references/core_workflow.md#L96-L135) · [ARIS research-lit](https://github.com/wanshuiyin/Auto-claude-code-research-in-sleep/blob/ae2e4ae49d12ed8cce01f4927c43c7ade97271df/skills/research-lit/SKILL.md) |
| 定义与前置条件、结构联系、主张驱动的设计与修订 | [Scholarflow 跨概念对应](https://github.com/w5711112/Unified-Scholarflow-Skills/blob/de78126b01db6df905720abe41136c8e7a645b92/plugins/drone-literature-scout-plugin/skills/obsidian-note-style/references/cross-course-concept-bridges.md) · [ARIS research-refine](https://github.com/wanshuiyin/Auto-claude-code-research-in-sleep/blob/ae2e4ae49d12ed8cce01f4927c43c7ade97271df/skills/research-refine/SKILL.md) · [ScholarSeed 验证设计](https://github.com/alibaba-damo-academy/ScholarSeed/blob/380ee71cf7305b7e8a3e98dc67c0899e790fe4b9/skills/community/design-research-validation/SKILL.md) |
| 选择材料，按主张深入原文与代码；人工访问后回读原任务 | [paper-reading](https://github.com/techdou/paper-reading/blob/7ca4642b42c77ce32c638591292f1527c343850d/SKILL.md#L55-L64) · [paper-code-study](https://github.com/baizhanxu/research-paper-code-study-codex-skill/blob/c6f94b8322f727edbd6e466c01fb785133d785ae/SKILL.md#L48-L80) · [academic-mcp](https://github.com/veale/academic-mcp/blob/c820f062c1f5357eb4f2ef378c4329fda61cf2d4/src/academic_mcp/core/fetch.py#L690-L929) · [Hermes handoff](https://github.com/humanitylabs-org/hermes-human-handoff/blob/7ae46d31e1d50533d9d7c8c01b774340b62f7e09/skills/human-browser-handoff/SKILL.md#L93-L117) · [Tandem](https://github.com/hydro13/tandem-browser/blob/3b613cfd4c299609ca7ca415d638c1b71c6ba5de/skill/SKILL.md#L420-L459) |
| 从事件提炼方法、核对授权、在任务上观察效果 | [Claudeception](https://github.com/blader/Claudeception/blob/62dbb91d1183a866b5cf40079265c825b2695843/SKILL.md)、[Hermes 维护工具](https://github.com/NousResearch/hermes-agent/blob/e62e699f4db35896c7a58e82941c4a294f88372e/tools/skill_manager_tool.py)、[pskoett](https://github.com/pskoett/pskoett-ai-skills/blob/3fc09517582cf84f74139399096fba9106564d54/skills/self-improvement/references/context-maintenance.md) 和 [SkillLens](https://github.com/microsoft/SkillLens/blob/471e833f4d507caf62f3ae00ac88ce335057bd49/data/meta_skills/quality_rubric_3dim.md) 的对应参考为 MIT。[Anthropic skill-creator](https://github.com/anthropics/skills/blob/6e83444ffacecd38b93d1be8381967de84a427f6/skills/skill-creator/SKILL.md) 与 [EvoSkill](https://github.com/sentient-agi/EvoSkill/blob/36f6f04952293d7054145550c2b9f0b0411bff1c/src/agent_profiles/skill_proposer/prompt.py) 的对应参考为 Apache-2.0。 |

## 技术依据

两包遵循 [Agent Skills 文件规范](https://agentskills.io/specification)。Allfold 自有代码采用 AGPL-3.0-only。本包按公开契约描述业务操作，未移入应用代码。初版核对基线为 PR #232 的合并提交；使用时以宿主发现的 schema 与 Query Guide 为准。[Research MCP](https://github.com/dylaaan-booob/allfold/blob/81e5b4d2430c6bc3bb5c3f0232ff2a0c16bc499d/docs/research.md) · [MCP adapter](https://github.com/dylaaan-booob/allfold/blob/81e5b4d2430c6bc3bb5c3f0232ff2a0c16bc499d/src/allfold/web/research_mcp.py) · [Query Guide 实现](https://github.com/dylaaan-booob/allfold/blob/81e5b4d2430c6bc3bb5c3f0232ff2a0c16bc499d/src/allfold/application/research_queries.py)

## 保留的 MIT 声明

以下六个版权声明及其共同的完整许可文本随原包改编部分保留。

```text
MIT License

Copyright (c) 2025 K-Dense Inc.
Copyright (c) 2025 Claude AI Research Skills Contributors
Copyright (c) 2025 Nous Research
Copyright (c) 2026 OurResearch
Copyright (c) 2026 Happy
Copyright (c) 2026 Arpit Gupta

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
