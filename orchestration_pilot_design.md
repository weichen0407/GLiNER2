# 研发编排 · 英文多轮小试设计

按 [15 项工具清单](orchestration_tools.json) 生成。[训练集](orchestration_pilot_v1/train.jsonl)有 **2,000 条**，[验证集](orchestration_pilot_v1/validation.jsonl)有 **500 条**。两份 JSONL 都保留完整历史；[审计报告](orchestration_pilot_v1/audit.json)记录配额、检查项及文件哈希。每个系列围绕一个独立的虚构项目或研发问题，包含首问和追问；同一项目换个名字或改写一遍不算新系列。

数据由虚构设备、故障、设计备选和不同使用条件组合，再由规则确定工具路线，最后渲染为英文。它是合成小试语料，不代表真实用户流量。从仓库根目录运行 `python scripts/build_orchestration_pilot.py --check`，可复核审计并逐字节比对两份成品；去掉 `--check` 可按固定种子重建。

## 训练和逐步推理

从仓库根目录启动训练脚本。

```sh
.venv/bin/python -m scripts.train_orchestration_pilot
```

脚本读取审计过的训练集和验证集，冻结编码器，只训练两个头，然后输出验证指标并保存 `runs/orchestration-pilot-v1/heads.pt`。可用 `--help` 查看参数，用 `--output` 保存到其他位置。

[逐步推理 Notebook](agent_orchestration_pilot_train.ipynb) 加载已有权重，依次展示输入、编码向量、分流分数、工具转移矩阵和最终路线。

## 同分布原则

目标是让训练与验证来自**同一套场景生成和标注规则**，并对齐关键维度的联合分布；不是把会话轮次当成相互独立的样本。独立抽样和切分的单位是问题系列。同一场景的追问、改写、历史分支和对照保留在同一分区。两边覆盖同样的领域和任务主线，但不共用虚构项目或换皮后的同一情境。

## 系列清单：领域 × 主线

每个系列按主线只归一类，允许它的各轮命中其他类别的工具，也允许在任一类别的研发追问之间穿插 `is_rd: false`。

领域也按项目的主要问题只归一类：**机械结构与材料、电子与嵌入式、热管理与能源、制造工艺与质量、传感与测量**。每个领域都按同一行比例覆盖五种主线，不把某类工具或主线绑定到单一领域。

| 系列主线 | 覆盖的任务 | 每个领域的训练 / 验证系列 | 训练系列 / 轮次 | 验证系列 / 轮次 |
|---|---|---:|---:|---:|
| 检索与证据 | 内部记录、网页案例、论文、专利、标准、材料 | 24 / 6 | 120 / 480 | 30 / 120 |
| 技术情报与查新 | 单家企业技术画像、跨企业技术全景、技术特征查新 | 16 / 4 | 80 / 320 | 20 / 80 |
| 方案与工程约束 | 问题拆解、备选方案、比较取舍、可行性、降本 | 24 / 6 | 120 / 480 | 30 / 120 |
| 技术复核与交付 | 核对证据、审查已有判断、起草或更新技术报告 | 20 / 5 | 100 / 400 | 25 / 100 |
| 历史依赖与分流 | 复用或重查、收窄范围、跨轮切换为通用任务再切回 | 16 / 4 | 80 / 320 | 20 / 80 |
| **合计** | | **100 / 25** | **500 / 2,000** | **125 / 500** |

## 轮次配额

下表每行是同一批轮次的一个分布维度，不叠加总量。长度只数 `query` 的英文词（按空白切分），不含历史和候选工具；入集前仍按实际编码检查整条输入，不能通过截断丢失关键条件。

| 维度 | 分桶顺序 | 训练条数 | 验证条数 |
|---|---|---:|---:|
| 分流 | `true` / `false` | 1,500 / 500 | 375 / 125 |
| 问题长度 | 短 1–20 词 / 中 21–70 词 / 长 71–150 词 | 600 / 1,000 / 400 | 150 / 250 / 100 |
| 路由难度 | 易 / 中 / 难 | 600 / 900 / 500 | 150 / 225 / 125 |
| 提问风格 | 分点列要求 / 连贯叙述 / 口语或省略 / 跳跃、自我修正或轻微错字 | 500 / 500 / 500 / 500 | 125 / 125 / 125 / 125 |
| 路线长度（只算 `true`） | 1 / 2 / 3 / 4–5 个工具 | 452 / 524 / 376 / 148 | 113 / 131 / 94 / 37 |
| 研发语境负例（只算 `false`） | 翻译或措辞润色 / 日程及团队协调 / 机械排版或数据搬运 | 200 / 176 / 124 | 50 / 44 / 31 |

### 交叉配额：风格 × 长度 × 分流

每格是**总轮次（其中 `false`）**，三组数字依次是短 / 中 / 长。各风格和长度下都约有 25% 负例；不要让「句子短」「有错字」「分点写」变成分流捷径。按这一轮的主要表达方式归桶，不按提问者角色、专业水平或路线难度归桶。

| 风格 | 写法清单 | 训练：短 / 中 / 长 | 验证：短 / 中 / 长 |
|---|---|---:|---:|
| 分点列要求 | 用编号、清单或显式字段列目标和限制 | 150 (38) / 250 (62) / 100 (25) | 37 (9) / 63 (16) / 25 (6) |
| 连贯叙述 | 用连续自然句交代背景和要求，不依赖列表 | 150 (37) / 250 (63) / 100 (25) | 37 (9) / 63 (16) / 25 (6) |
| 口语或省略 | 对话语气、缩写、片段或指代；关键条件仍可判定 | 150 (38) / 250 (62) / 100 (25) | 38 (10) / 62 (15) / 25 (7) |
| 跳跃或自我修正 | 背景与要求交错、自我修正或轻微错字；最终要求明确 | 150 (37) / 250 (63) / 100 (25) | 38 (10) / 62 (15) / 25 (6) |

### 交叉配额：难度 × 分流

| 难度 | 判定依据 | 训练：总轮次（`false`） | 验证：总轮次（`false`） |
|---|---|---:|---:|
| 易 | 目标和分流明确，不靠历史或隐含约束 | 600 (150) | 150 (38) |
| 中 | 要区分近邻工具、应用一个限制，或组合多个明确动作 | 900 (225) | 225 (56) |
| 难 | 可见历史或多个约束共同改变路线；或须在强研发语境中识别明确的通用任务 | 500 (125) | 125 (31) |

- **工具和负例的最低覆盖。** 每个工具至少在训练中有 20 个、验证中有 5 个来自不同系列的单工具轮次，另覆盖它在合理多步路线中的位置。至少 200 条训练负例、50 条验证负例出现在已有研发调用之后。纯 CAD 执行、试验执行、专利实施风险筛查等暂不纳入，不能为了达到负例配额把未支持的专业任务当作通用任务。
- **最小对照计入总数。** 训练 160 对、验证 40 对，均占各自轮次的 16%。各有一半固定当前提问，只改一个可见历史调用；另一半固定历史，只改一条能改变路由的要求。两条都留下；验证报告同时看分流、正例的完整有序路线、对照两条均正确的比例。

## 抽样与历史

1. 先为系列分配领域和主线，在各格内按固定种子分区；同一情境的近重复、改写和历史分支不跨分区。两边使用同一套写法、规则和验收口径。训练有 3 / 4 / 5 条轮次的系列分别为 **120 / 260 / 120**，验证为 **30 / 65 / 30**。普通系列是一条连续会话；对照系列的两个分支各自连续编号，合计 4 或 5 条。所有构造出来的原始轮次均入集，不抽散对照，也不跳过中间轮次。
2. `history` 记录该会话路径当前轮之前的**全部**模拟调用，含顺序和重复项；首轮为空，范围外轮次不追加调用。原始训练和验证 JSONL 都不设 K，也不截断。若未来微调需要 `last_k`，在微调读取环节配置，之后检查窗口内的标签是否依然可判定；不改写原始文件。

## 生成验收清单

| 检查项 | 通过条件 |
|---|---|
| 硬配额 | 核对两个分区各自的系列数、轮次数、交叉格和对照数；不能只核对总量或单维度边际。 |
| 防止学到写法捷径 | 用 `长度 × 难度`、`风格 × 难度`、`工具 × 风格` 检查两边的占比和空桶。发现常用工具只在一种风格、难题只在长问里，补相应场景，不复制句子。 |
| 历史同分布 | 比较首问 / 追问、历史 0 / 1–2 / 3–5 / 6+ 次调用及其正负例分布。锁定 K 后再比较可见历史和对照条件；不只在验证集集中塞边界例。 |
| 必然关联 | `false` 的路线必须为空；首轮历史必须为空；历史对照只能出现在有可见历史差异的轮次。不强行填这些不可能的组合。 |
| 隔离与可复现 | 排查跨分区换皮项目、近重复和对照拆分；报告两边的格子计数与比例差。领域、风格、难度、对照 ID 只用于抽样和验收，不进入模型的 `input`。 |

## 英文多轮样例

以下为设计例，不计入配额。[正式格式预览](orchestration_pilot_examples.jsonl) 将这五组写成 22 条 JSONL 记录，包含唯一 ID、会话和轮次。预览保留完整历史（最多 4 次调用），不是为小试锁定 K。路线为 `[]` 时 `is_rd: false`；其余为 `true`。样例中的模拟调用等于标注路线，分支各自累积历史。

### A. 密封测试：专用证据、指定专利、纯翻译

| 轮次 | English query | 标准路线 |
|---:|---|---|
| 1 | First find the IPX4 test method in IEC 60529. Then pull Alder's internal spray-test notes. | `standards_lookup → project_lookup` |
| 2 | Any peer-reviewed studies on splash leakage around split gasket seams? | `literature_search` |
| 3 | Now pull the independent claims of patent US7654321B2. No novelty assessment. | `patent_search` |
| 4 | Just translate this heading into French: “Alder enclosure spray test results.” | `[]` |

### B. 压缩机对标：企业画像、技术全景、查新

| 轮次 | English query | 标准路线 |
|---:|---|---|
| 1 | Give me a technical profile of Northstar Pumps' low-noise compressor R&D. Include its product focus and engineering capabilities. | `company_intel` |
| 2 | Zoom out. How have low-noise compressor layouts changed across manufacturers over the past five years? | `technology_landscape` |
| 3 | List earlier patents describing a two-stage elastomer compressor mount. Just the list. | `patent_search` |
| 4 | Now check whether earlier disclosures already show this particular feature: two offset elastomer stages on a single mount. | `prior_art_check` |

### C. 壳体改造：口语、长约束、降本

| 轮次 | English query | 标准路线 |
|---:|---|---|
| 1 | Find gasket materials with published compression-set data at 120 °C. | `material_search` |
| 2 | Screws are a pain. Give me three other ways to keep this cover shut. | `concept_generate` |
| 3 | We have one prototype option left for Harbor's sensor enclosure: a snap-fit lid with two identical nylon clips. The proposed geometry needs to hold a 40 N opening load at 80 °C and must fit within a 5 mm assembly envelope. The supplier gave us room-temperature strength data but no high-temperature creep data. Please assess only whether this exact option is credible under those constraints and point out the missing validation. Don't look up alternative designs, propose changes, or write a separate report. | `feasibility_assess` |
| 4 | Actually, the clip cost is the issue now. Using the supplied BOM, suggest savings that keep the load rating. A quick list, no report. | `cost_optimize` |

### D. 项目评审：跳跃表达与研发语境里的硬负例

| 轮次 | English query | 标准路线 |
|---:|---|---|
| 1 | Can you clean up the thermal review? Actually, leave the wording alone. I need you to flag claims the test results don't support. | `review` |
| 2 | Take the approved findings and turn them into a one-page decision memo. Include the chosen option and the open questions. | `report` |
| 3 | Same thermal memo. Just fix capitalization in the headings; don't change the conclusions. | `[]` |
| 4 | One actual update: add a section to the memo recording the agreed cold-start test as a release condition. | `report` |

### E. 同一句追问：只改变一次历史调用

| 分支 / 轮次 | English query | 标准路线 |
|---|---|---|
| A / 1 | Pull Scout's internal vibration test notes, then compare the two traces. | `project_lookup → analyze` |
| B / 1 | Compare the two Scout vibration traces I pasted here. Don't pull any internal records. | `analyze` |
| A、B / 2 | Put that comparison into a short technical memo. | `report` |
| A、B / 3 | First find public engineering case studies for these vibration fixes. Then use Scout's internal notes to compare the options; skip the project lookup if it already ran. No new memo. | A: `research → analyze`；B: `research → project_lookup → analyze` |

第 3 轮开始前，A 的 `history` 是 `[project_lookup, analyze, report]`，B 的是 `[analyze, report]`。至少保留最近 3 次调用才看得见区别；K = 2 时两条不能保留不同标签。
