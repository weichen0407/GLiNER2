"""Encoder, heads and checkpoint format for the GLiNER2.5-Decide pilot."""

import json
import math
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import torch
from torch import nn

from gliner2 import AutoExtractor

START = "START"
STOP = "STOP"
TRAIN_COMMAND = ".venv/bin/python -m scripts.train_orchestration_pilot"


def resolve_encoder_device(device="auto"):
    if device == "auto":
        device = "mps" if torch.backends.mps.is_available() else "cpu"
    return torch.device(device)


class PilotEncoder:
    def __init__(self, model_dir, catalog_path, device):
        if not catalog_path.is_file():
            raise FileNotFoundError(f"找不到工具清单：{catalog_path}。请从仓库根目录运行。")
        if not (model_dir / "model.safetensors").is_file():
            raise FileNotFoundError(f"找不到本地模型权重：{model_dir}")

        self.model_dir = model_dir
        self.device = device
        self.catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        self.tool_labels = {tool["id"]: tool["description"] for tool in self.catalog}
        if len(self.catalog) != 15 or len(self.tool_labels) != 15:
            raise ValueError("小试工具清单需要 15 个不同的工具 ID。")
        if {START, STOP}.intersection(self.tool_labels):
            raise ValueError("工具 ID 不能使用 START 或 STOP。")
        self.from_ids = (START, *self.tool_labels)
        self.to_ids = (*self.tool_labels, STOP)
        self.from_index = {name: index for index, name in enumerate(self.from_ids)}
        self.to_index = {name: index for index, name in enumerate(self.to_ids)}

        self.model = AutoExtractor.from_pretrained(
            str(model_dir), map_location="cpu", local_files_only=True
        )
        self.model.eval().requires_grad_(False).to(device)
        self.schema = self.model.create_schema().classification(
            "orchestration",
            {**self.tool_labels, STOP: "End the plan when no further agent is needed."},
            prompt="Plan the workflow for the current user's request.",
        ).build()
        if tuple(self.schema["classifications"][0]["labels"]) != self.to_ids:
            raise ValueError("推理 schema 的候选顺序与工具清单不一致。")

    def collate_inputs(self, records):
        texts = []
        for record in records:
            data = record["input"]
            tool_chain = " → ".join(data["history"]) or "无"
            texts.append(f"历史工具调用：{tool_chain}\n当前用户输入：{data['query']}")
        batch = self.model.processor.collate_fn_inference(
            [(text, self.schema) for text in texts],
            max_len=None,
            architecture=self.model.architecture,
            error_policy="raise",
        )
        if list(batch.original_texts) != texts:
            raise RuntimeError("编码器未保留完整输入。")
        return batch

    @torch.no_grad()
    def encode_batch(self, batch):
        batch = batch.to(self.device)
        hidden = self.model.encode_tokens(batch)
        assert hidden.shape[:2] == batch.input_ids.shape
        _, embeddings = self.model.processor.extract_embeddings_from_batch(
            hidden, batch.input_ids, batch
        )
        markers = torch.stack([torch.stack(row[0]) for row in embeddings]).to(
            device="cpu", dtype=torch.float32
        )
        if markers.shape != (len(embeddings), len(self.to_ids) + 1, self.model.hidden_size):
            raise RuntimeError("编排 schema 的向量维度与训练时不一致。")
        if not torch.isfinite(markers).all():
            raise RuntimeError("编排 schema 的向量包含无效数值。")
        return markers

    def decode_route(self, matrix):
        selected = []
        current = START
        allowed = torch.ones(len(self.to_ids), dtype=torch.bool, device=matrix.device)
        stop_index = self.to_index[STOP]
        allowed[stop_index] = False
        for _ in self.to_ids:
            scores = matrix[self.from_index[current]].masked_fill(~allowed, -torch.inf)
            column = int(scores.argmax())
            next_tool = self.to_ids[column]
            if next_tool == STOP:
                return selected
            selected.append(next_tool)
            allowed[column] = False
            allowed[stop_index] = True
            current = next_tool
        raise RuntimeError("路线没有在候选上限内停止")


class TransitionHead(nn.Module):
    def __init__(self, hidden_size, projection_size=128):
        super().__init__()
        self.from_proj = nn.Linear(hidden_size, projection_size, bias=False)
        self.to_proj = nn.Linear(hidden_size, projection_size, bias=False)
        self.scale = math.sqrt(projection_size)

    def forward(self, markers):
        current = self.from_proj(markers[..., :-1, :])
        options = self.to_proj(markers[..., 1:, :])
        return (current @ options.transpose(-1, -2)) / self.scale


def _checkpoint_metadata(encoder):
    return {
        "format_version": 1,
        "model_config_sha256": sha256((encoder.model_dir / "config.json").read_bytes()).hexdigest(),
        "catalog": encoder.catalog,
        "hidden_size": encoder.model.hidden_size,
    }


def save_heads(path, encoder, heads):
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as directory:
        temporary_path = Path(directory) / path.name
        torch.save(
            {
                **_checkpoint_metadata(encoder),
                "projection_size": heads[1].from_proj.out_features,
                "heads_state_dict": heads.state_dict(),
            },
            temporary_path,
        )
        temporary_path.replace(path)


def load_heads(path, encoder):
    if not path.is_file():
        raise FileNotFoundError(f"找不到 {path}。请从仓库根目录运行 {TRAIN_COMMAND}。")
    saved = torch.load(path, map_location="cpu", weights_only=True)
    if any(saved[key] != value for key, value in _checkpoint_metadata(encoder).items()):
        raise ValueError("权重与当前基础模型配置或有序工具清单不匹配。")
    heads = nn.ModuleList([
        nn.Linear(encoder.model.hidden_size, 1),
        TransitionHead(encoder.model.hidden_size, saved["projection_size"]),
    ])
    heads.load_state_dict(saved["heads_state_dict"], strict=True)
    return heads.eval().requires_grad_(False)
