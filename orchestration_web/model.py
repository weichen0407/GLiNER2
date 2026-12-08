"""Inference with the trained heads from agent_orchestration_pilot_train.ipynb."""

import json
import math
from hashlib import sha256
from time import perf_counter

import torch
from torch import nn

from gliner2 import AutoExtractor


START = "START"
STOP = "STOP"
MAX_INPUT_TOKENS = 2048


class TransitionHead(nn.Module):
    def __init__(self, hidden_size, projection_size):
        super().__init__()
        self.from_proj = nn.Linear(hidden_size, projection_size, bias=False)
        self.to_proj = nn.Linear(hidden_size, projection_size, bias=False)
        self.scale = math.sqrt(projection_size)

    def forward(self, markers):
        current = self.from_proj(markers[..., :-1, :])
        options = self.to_proj(markers[..., 1:, :])
        return (current @ options.transpose(-1, -2)) / self.scale


class OrchestrationModel:
    def __init__(self, model_dir, heads_path, catalog_path, device, progress):
        self.device = torch.device(
            ("mps" if torch.backends.mps.is_available() else "cpu")
            if device == "auto"
            else device
        )
        torch.set_num_threads(4)
        if not (model_dir / "model.safetensors").is_file():
            raise FileNotFoundError(f"找不到基础模型权重（{model_dir}）")
        if not heads_path.is_file():
            raise FileNotFoundError(f"找不到已训练的编排头（{heads_path}）。请在训练 notebook 运行第 4b 节。")

        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        labels = {tool["id"]: tool["description"] for tool in catalog}
        self.tool_ids = tuple(labels)
        self.rows = (START, *labels)
        self.columns = (*labels, STOP)
        self.row_index = {name: index for index, name in enumerate(self.rows)}
        self.column_index = {name: index for index, name in enumerate(self.columns)}

        progress("读取基础模型权重")
        self.model = AutoExtractor.from_pretrained(
            str(model_dir), map_location="cpu", local_files_only=True
        )
        self.model.eval().requires_grad_(False).to(self.device)
        self.schema = self.model.create_schema().classification(
            "orchestration",
            {**labels, STOP: "End the plan when no further agent is needed."},
            prompt="Plan the workflow for the current user's request.",
        ).build()
        if tuple(self.schema["classifications"][0]["labels"]) != self.columns:
            raise ValueError("推理 schema 的候选顺序与工具清单不一致。")

        progress("读取已训练的编排头")
        saved = torch.load(heads_path, map_location="cpu", weights_only=True)
        if (
            saved["format_version"] != 1
            or saved["model_config_sha256"] != sha256((model_dir / "config.json").read_bytes()).hexdigest()
            or saved["catalog"] != catalog
            or saved["hidden_size"] != self.model.hidden_size
        ):
            raise ValueError("编排头权重与基础模型或有序工具清单不匹配。")

        self.gate = nn.Linear(self.model.hidden_size, 1)
        self.route_head = TransitionHead(self.model.hidden_size, saved["projection_size"])
        heads = nn.ModuleList([self.gate, self.route_head])
        heads.load_state_dict(saved["heads_state_dict"], strict=True)
        heads.eval().requires_grad_(False)
        if self.device.type == "mps":
            torch.mps.synchronize()

    def decode_route(self, scores):
        plan = []
        current = START
        allowed = torch.ones(len(self.columns), dtype=torch.bool)
        stop_index = self.column_index[STOP]
        allowed[stop_index] = False

        for _ in self.columns:
            row = scores[self.row_index[current]]
            column = row.masked_fill(~allowed, -torch.inf).argmax().item()
            next_tool = self.columns[column]
            if next_tool == STOP:
                return plan
            plan.append(next_tool)
            allowed[column] = False
            allowed[stop_index] = True
            current = next_tool
        raise RuntimeError("路线没有在候选上限内停止。")

    @torch.no_grad()
    def predict(self, query, history):
        unknown = [tool for tool in history if tool not in self.tool_ids]
        if unknown:
            raise ValueError(f"历史中有未知工具 ID（{', '.join(unknown)}）")

        if self.device.type == "mps":
            torch.mps.synchronize()
        started = perf_counter()
        tool_chain = " → ".join(history) or "无"
        prompt = f"历史工具调用：{tool_chain}\n当前用户输入：{query}"
        batch = self.model.processor.collate_fn_inference(
            [(prompt, self.schema)],
            max_len=None,
            architecture=self.model.architecture,
            error_policy="raise",
        )
        input_tokens = int(batch.attention_mask.sum())
        if input_tokens > MAX_INPUT_TOKENS:
            raise ValueError(
                f"编排输入共 {input_tokens} tokens，超过本地网页的 {MAX_INPUT_TOKENS} tokens 上限。"
                "请缩短需求或历史，模型将重新读取完整输入。"
            )
        if list(batch.original_texts) != [prompt]:
            raise RuntimeError("编码器未保留完整输入。")

        batch = batch.to(self.device)
        hidden = self.model.encode_tokens(batch)
        _, embeddings = self.model.processor.extract_embeddings_from_batch(
            hidden, batch.input_ids, batch
        )
        markers = torch.stack(embeddings[0][0]).to(device="cpu", dtype=torch.float32)
        if markers.shape != (len(self.columns) + 1, self.model.hidden_size):
            raise RuntimeError("编排 schema 的向量维度与训练时不一致。")

        is_rd = self.gate(markers[0]).item() >= 0
        scores = self.route_head(markers)
        if not torch.isfinite(scores).all():
            raise RuntimeError("转移矩阵包含无效分数。")
        plan = self.decode_route(scores) if is_rd else []
        maximum = divmod(scores.argmax().item(), len(self.columns))
        elapsed_ms = (perf_counter() - started) * 1000
        return {
            "prediction": {"is_rd": is_rd, "plan": plan},
            "matrix": {
                "rows": self.rows,
                "columns": self.columns,
                "scores": scores.tolist(),
                "maximum": maximum,
            },
            "inference_ms": elapsed_ms,
            "input_tokens": input_tokens,
        }
