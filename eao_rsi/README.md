# EAO RSI

## 阶段 2 · Agent、Tool 与 Skill 注册

先激活 EAO RSI 环境，在 GLiNER2 仓库根目录执行：

```bash
source eao_rsi/.venv/bin/activate
python -m eao_rsi.cli registry validate --config eao_rsi/configs/fixture.yaml
python -m eao_rsi.cli registry smoke --config eao_rsi/configs/fixture.yaml
python -m unittest discover -s tests/eao_rsi -v
```

`fixture.yaml` 引用同目录的 `registry.fixture.yaml`。`validate` 输出注册项、权限、schema、prompt ID，以及仓库规则、旧小试设计、工具目录和审计清单的 SHA-256。`smoke` 逐个试跑 6 个教师角色、2 个出题实例、8 个工具和假 EAO、假训练器，输出各次输入和结果。这里的模型与 prompt ID 只绑定离线 fixture。预算、超时和允许工具写入配置，整图的调度由下一阶段接入。

独立调用工具时需要带上已注册的 Agent ID。实验工具与 EAO 可以预测的工具 ID 各有自己的清单。

```bash
python -m eao_rsi.cli registry call-tool --config eao_rsi/configs/fixture.yaml \
  --agent-id teacher-planner --tool-id check_split \
  --input '{"entries":[{"scenario_group_id":"fixture-group","split":"train"}]}'
```

## 阶段 1 · 离线审核骨架

用离线 fixture 验证 LangGraph 的前置审核、执行、后置审核和跨进程恢复。默认运行目录是 `runs/eao_rsi/`。每次运行有独立的 LangGraph SQLite 检查点、SQLite 审计账本、配置清单和输入输出 JSON。

## 安装和验证

在仓库根目录执行。需要 Python 3.11+ 和 macOS 或 Linux。

```bash
python3 -m venv eao_rsi/.venv
eao_rsi/.venv/bin/python -m pip install -r eao_rsi/requirements.txt
eao_rsi/.venv/bin/python -m unittest discover -s tests/eao_rsi -v
```

## 手工走一轮

以下命令用 `jq` 从当前停点生成审批文件。第一次 `run` 停在 `before`，目录中只有输入。批准后停在 `after`，可检查输出。再次批准后运行状态为 `completed`。每条 CLI 命令都是新进程。

```bash
EAO_PY=eao_rsi/.venv/bin/python
EAO_RUN=fixture-$(date -u +%Y%m%dT%H%M%S)

"$EAO_PY" -m eao_rsi.cli run --run-id "$EAO_RUN" \
  --config eao_rsi/configs/fixture.yaml --review step
"$EAO_PY" -m eao_rsi.cli inspect --run-id "$EAO_RUN"

approve_fixture_gate() {
  "$EAO_PY" -m eao_rsi.cli status --run-id "$EAO_RUN" |
    jq -e --arg id "$1" '.pending_gate | select(. != null) |
      {decision_id:$id, gate_id, checkpoint_id, packet_sha256,
       reviewer:"local-reviewer", action:"approve"}' \
      > "runs/eao_rsi/$EAO_RUN/$1.json" &&
  "$EAO_PY" -m eao_rsi.cli resume --run-id "$EAO_RUN" \
    --decision "runs/eao_rsi/$EAO_RUN/$1.json"
}

approve_fixture_gate approve-input
"$EAO_PY" -m eao_rsi.cli inspect --run-id "$EAO_RUN"
approve_fixture_gate approve-output
"$EAO_PY" -m eao_rsi.cli inspect --run-id "$EAO_RUN"
```

`inspect` 可选 `--gate-id` 查看某个停点的完整产物。审批动作也可用 `hold` 或 `reject`。同一个 `decision_id` 重交返回 `duplicate_decision: true`，新审批必须匹配当前 gate、checkpoint 和 SHA-256。运行夹具时关闭模型遥测，所有产物留在本地。
