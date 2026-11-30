# 研发 Agent 编排 · 合成数据生成规则

这份规则定义如何从虚构会话生成训练样本，对应 [编排 demo](agent_orchestration_demo.ipynb)。首批 [英文多轮小试](orchestration_pilot_design.md) 已按以下格式保存训练和验证数据及审计结果。

## 1. 可调整参数

```yaml
tool_catalog: orchestration_tools.json  # 有序清单，包含工具 ID 和模型使用的英文描述

history:
  mode: full                  # 原始数据和 demo 保留全部先前工具调用
  max_tool_calls: null        # 不截断；微调时如有需要另设 K

generation:
  language: en                # 用户问题默认用英语
  scenario_count: null        # 待定，虚构场景数
  turns_per_session: null     # 待定，可按区间采样
  variants_per_scenario: null # 待定，表达改写和历史分支的数量
  allow_repeat_in_plan: false # 当前 demo 同一轮内每个工具最多选一次
```

### 工具清单 v1

[工具清单](orchestration_tools.json) 是 demo 和后续生成器共用的候选表，含 15 个工具，保留原 5 个 ID 及顺序。数组顺序即注册顺序；`description` 原样作为模型的英文候选说明。`START` 和 `STOP` 不属于工具，分别只增加一行和一列，所以转移矩阵是 **16 × 16**。

工具按用户可辨别的任务划分，不和 MCP 接口一一对应。范围是研发情报和工程决策；不接入真实 MCP，不运行 CAD、仿真或实验。参考[智慧芽 MCP 市场](https://open.zhihuiya.com/marketplace/mcp-servers)的[专利与文献融合检索](https://open.zhihuiya.com/marketplace/mcp-servers/patsnap-search)、[标准检索](https://open.zhihuiya.com/marketplace/mcp-servers/s-telecom-mcp-tools)、[材料搜索](https://open.zhihuiya.com/marketplace/mcp-servers/materials-search-mcp)、[降本案例库](https://open.zhihuiya.com/marketplace/mcp-servers/cost-case-apps)、[企业科创力评估](https://open.zhihuiya.com/marketplace/mcp-servers/company-intelligence-mcp)、[技术全景分析](https://open.zhihuiya.com/marketplace/mcp-servers/patent-landscape)、[查新检索](https://open.zhihuiya.com/marketplace/mcp-servers/novelty-search-lite)、[TRIZ 创新方案](https://open.zhihuiya.com/marketplace/mcp-servers/triz-solution-apps)、[工程可行性分析](https://open.zhihuiya.com/marketplace/mcp-servers/feasibility-apps-mcp)和[研发降本](https://open.zhihuiya.com/marketplace/mcp-servers/deepcost-mcp)。

下列英文请求用于验收标注边界，不进入训练集。每条在空历史下只命中表内对应的一个工具。

| 工具 ID | 单工具请求 |
|---|---|
| `research` | Find public engineering case studies of replacing enclosure screws with clips. |
| `project_lookup` | Pull the thermal cycle test records from our internal Project Alder folder. |
| `analyze` | Compare the two seal designs in this table and recommend one based on the supplied results. |
| `review` | Check whether the reported tests support the stated conclusion. |
| `report` | Turn these approved engineering findings into a one-page decision memo. |
| `literature_search` | Find peer-reviewed papers reporting thermal cycling results for silicone seals. |
| `patent_search` | List earlier patents describing a snap-fit cover with two offset latches. |
| `standards_lookup` | Find the clause in IEC 60529 that specifies the IPX4 test method. |
| `material_search` | Find gasket materials with published compression-set data at 120 °C. |
| `company_intel` | Profile Northstar Pumps' thermal-management products and R&D capabilities. |
| `technology_landscape` | Map how compact heat-pump designs have evolved across manufacturers over the past five years. |
| `prior_art_check` | Check whether earlier disclosures already describe my snap-fit cover with two offset latches. |
| `concept_generate` | Propose three new ways to hold the enclosure shut without screws. |
| `feasibility_assess` | Given these loads and dimensions, can the proposed clip keep the cover shut at 80 °C? |
| `cost_optimize` | Using this BOM, propose ways to cut enclosure cost without changing its load rating. |

### 标注边界

- **看请求的交付物。** 找专利或读指定专利都用 `patent_search`；找论文或读指定论文都用 `literature_search`。只有判断技术特征是否已有公开时才用 `prior_art_check`。专利实施风险筛查和合作伙伴发现暂不纳入小试，不伪装成查新或通用负例。
- **区分已有证据、新方案和评估。** 找公开工程案例用 `research`，拆解问题或对比给定选项用 `analyze`，提新做法用 `concept_generate`，判断给定做法能否达标用 `feasibility_assess`，检查已有判断的依据用 `review`。明确要论文、专利或标准时用对应的专门工具。
- **不把工具内部步骤写进路线。** 查新初筛内部需要检索，不自动追加 `patent_search`；若用户单独要求交付专利清单才加。用户需要独立的技术报告或简报时才加 `report`。
- **研发主题不等于需要研发编排。** 对同一份测试报告，“Translate this test report title into French” 标 `false / []`；“Check whether the reported tests support the stated conclusion” 标 `true / [review]`。

## 2. 正式样本格式

数据按 JSONL 保存：每行一个 JSON 对象，对应用户的一轮提问。编码器只读取 `input.query` 和 `input.history`，`target` 提供监督信号。见 [22 条英文样例](orchestration_pilot_examples.jsonl)。

| 元数据 | 规则 |
|---|---|
| `id` | 轮次记录的唯一 ID，格式为 `<session_id>:<turn>`，在训练或验证抽样后保持不变。 |
| `scenario_id` | 问题系列 ID，同一系列的会话分支、对照和改写共用；按它切分数据。 |
| `session_id` | 会话路径的唯一 ID；同场景的不同历史分支有不同 ID。 |
| `turn` | 从 1 开始的原始用户轮次。抽掉中间轮次也不重新编号。 |

```json
{
  "id": "battery-a:2",
  "scenario_id": "battery",
  "session_id": "battery-a",
  "turn": 2,
  "input": {
    "query": "Check public product pages for how others handle this, compare their approaches, and update the report. Skip the project lookup if it has already run.",
    "history": ["project_lookup", "analyze", "report"]
  },
  "target": {
    "is_rd": true,
    "plan": ["research", "analyze", "report"]
  }
}
```

| 标签 | 标注 | 线上行为 |
|---|---|---|
| `is_rd: true` | `plan` 是非空的有序工具 ID 列表 | 由 Harness 按计划执行 |
| `is_rd: false` | `plan: []` | 将用户请求交给通用模型 |

对研发样本，训练代码在 `plan` 前后补 `START` 和 `STOP`，并逐步监督正确的下一工具。对范围外样本，只训练 `is_rd` 判断。

## 3. 从虚构场景生成会话

1. **先定场景事实和标准行为。** 虚构一个项目、研发目标和任务限制，写下允许使用的能力、哪些步骤必要，以及哪些步骤有先后依赖。例子包括技术查新、方案优化、方案对比、复核和补充报告。
2. **先写完整会话，再逐轮展开。** 为每轮编写用户提问、标准标签、以及这一轮模拟实际调用的工具。生成某轮记录时，先取截至该轮开始的工具历史，再追加本轮调用供下轮使用。首轮历史为 `[]`。本轮实际未调用工具时，下一轮沿用已有历史。
3. **改写表达。** 用书面提问、短句、口语、省略、错字或中英混写表达同一意图。保留影响路由的限定词，例如「只看内部资料」「加一轮复核」「调用过就跳过」。语义和历史相同的改写沿用同一标签。
4. **造会改变标签的对照。** 可以固定当前问题，只改变历史里是否有某次工具调用。也可以固定历史，只把「查一下外部资料」改为「只看内部资料」，观察路线是否相应增删步骤。
5. **造范围外和话题切换样本。** 包括普通生活问题、带研发词汇但实际是通用任务的提问，以及已有研发工具历史、当前轮突然改问通用问题的会话。`is_rd` 依据当前轮的实际诉求和可见历史标注。

用户问题、项目、附件内容和工具事件均从零合成。可以让语言模型生成表达变体，再按场景规则或人工复核确定标签。标注遇到两条同样可行的路线时，先确认哪些顺序是业务约束，再定一条一致的标准路线。对无法确定目标路线的样本，先留待复核。

## 4. 历史的生成和截断

- 完整历史保留工具的调用顺序与重复项。上轮调用过 `report` 的用户，这一轮仍可能要求更新报告。
- 当前接口的工具名只能说明曾经调用过。涉及成功、失败或结果是否可复用的训练标签，需要有相应的可见信息支持。
- demo 和原始数据都保留完整历史。微调时如果需要 `last_k`，再按最后 `k` 次**工具调用**切片，不改写原始 JSONL。依据实际序列长度和关键调用的距离选择 `k`；微调、验证和线上使用相同窗口，并检查截断后是否出现不可区分的对照。
- 如果 Harness 有「整个会话里调用过就跳过」这类确定规则，可以让它检查完整记录。若只用模型做该判断，相关调用必须在模型可见的历史里。

## 5. 生成后验收

- `id` 不重复，并与 `session_id` 和 `turn` 一致；每个会话只属于一个 `scenario_id`。
- `input` 只包含 `query` 和 `history`。首轮历史为空。任意历史事件都发生在当前提问之前。
- `is_rd` 为布尔值。研发样本的 `plan` 非空，工具都在当前候选表内，顺序符合场景依赖。范围外样本的 `plan` 为空。
- 同一虚构场景的整段会话、历史分支和措辞改写放在同一分区。用 `scenario_id` 分组切分训练和留出集。
- 留出集至少检查同义改写、同问题不同工具历史、研发会话内切换到范围外话题。若启用窗口，还要检查窗口边界。分别记录 `is_rd` 匹配率与完整有序 `plan` 匹配率，便于区分分流错误和编排错误。
