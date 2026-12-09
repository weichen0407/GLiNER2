"""Serve the pilot encoder and trained routing heads."""

from time import perf_counter

import torch

from scripts.orchestration_pilot_model import (
    TRAIN_COMMAND,
    PilotEncoder,
    load_heads,
    resolve_encoder_device,
)

MAX_INPUT_TOKENS = 2048


class OrchestrationModel:
    def __init__(self, model_dir, heads_path, catalog_path, device, progress):
        self.device = resolve_encoder_device(device)
        torch.set_num_threads(4)
        if not heads_path.is_file():
            raise FileNotFoundError(f"找不到已训练的编排头（{heads_path}）。请运行 {TRAIN_COMMAND}。")

        progress("读取基础模型权重")
        self.encoder = PilotEncoder(model_dir, catalog_path, self.device)
        self.tool_ids = tuple(self.encoder.tool_labels)
        self.rows, self.columns = self.encoder.from_ids, self.encoder.to_ids

        progress("读取已训练的编排头")
        self.gate, self.route_head = load_heads(heads_path, self.encoder)
        if self.device.type == "mps":
            torch.mps.synchronize()

    @torch.no_grad()
    def predict(self, query, history):
        unknown = [tool for tool in history if tool not in self.tool_ids]
        if unknown:
            raise ValueError(f"历史中有未知工具 ID（{', '.join(unknown)}）")

        if self.device.type == "mps":
            torch.mps.synchronize()
        started = perf_counter()
        batch = self.encoder.collate_inputs([{"input": {"query": query, "history": history}}])
        input_tokens = int(batch.attention_mask.sum())
        if input_tokens > MAX_INPUT_TOKENS:
            raise ValueError(
                f"编排输入共 {input_tokens} tokens，超过本地网页的 {MAX_INPUT_TOKENS} tokens 上限。"
                "请缩短需求或历史，模型将重新读取完整输入。"
            )

        markers = self.encoder.encode_batch(batch)[0]
        is_rd = self.gate(markers[0]).item() >= 0
        scores = self.route_head(markers)
        if not torch.isfinite(scores).all():
            raise RuntimeError("转移矩阵包含无效分数。")
        plan = self.encoder.decode_route(scores) if is_rd else []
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
