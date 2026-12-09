"""Train and evaluate the routing heads on the audited orchestration pilot data."""

import argparse
import json
import math
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from time import perf_counter

import torch
from torch import nn
from torch.nn import functional as F

from scripts.orchestration_pilot_model import (
    START,
    STOP,
    PilotEncoder,
    TransitionHead,
    resolve_encoder_device,
    save_heads,
)

ROOT = Path(__file__).resolve().parents[1]
IGNORE_INDEX = -100


def token_lengths(encoder, records):
    lengths = []
    for start in range(0, len(records), 32):
        batch = encoder.collate_inputs(records[start:start + 32])
        lengths.extend(batch.attention_mask.sum(dim=1).tolist())
    return lengths


def encode_split(encoder, name, records, lengths, *, batch_size):
    assert len(records) == len(lengths)
    order = sorted(range(len(records)), key=lengths.__getitem__)
    vectors = torch.empty(
        len(records), len(encoder.to_ids) + 1, encoder.model.hidden_size, dtype=torch.float32
    )
    started = perf_counter()
    for batch_number, start in enumerate(range(0, len(order), batch_size), start=1):
        indices = order[start:start + batch_size]
        batch = encoder.collate_inputs([records[index] for index in indices])
        assert batch.attention_mask.sum(dim=1).tolist() == [lengths[index] for index in indices]
        vectors[indices] = encoder.encode_batch(batch)
        done = start + len(indices)
        if batch_number == 1 or batch_number % 25 == 0 or done == len(order):
            elapsed = perf_counter() - started
            print(f"{name}: {done}/{len(order)}，已用 {elapsed:.1f} 秒", flush=True)
    return vectors


def read_pilot_data(data_dir):
    audit = json.loads((data_dir / "audit.json").read_text(encoding="utf-8"))
    assert audit["history_mode"] == "full" and audit["max_tool_calls"] is None
    splits = {}
    for name, expected_count in (("train", 2000), ("validation", 500)):
        payload = (data_dir / f"{name}.jsonl").read_bytes()
        assert sha256(payload).hexdigest() == audit["splits"][name]["sha256"], name
        records = [json.loads(line) for line in payload.splitlines()]
        assert len(records) == expected_count
        splits[name] = records

    train_records, validation_records = splits["train"], splits["validation"]
    assert {row["scenario_id"] for row in train_records}.isdisjoint(
        row["scenario_id"] for row in validation_records
    )
    return audit, train_records, validation_records


def preflight_inputs(encoder, train_records, validation_records):
    train_lengths = token_lengths(encoder, train_records)
    validation_lengths = token_lengths(encoder, validation_records)
    all_lengths = train_lengths + validation_lengths
    longest_index = max(range(len(all_lengths)), key=all_lengths.__getitem__)
    record = (train_records + validation_records)[longest_index]
    batch = encoder.collate_inputs([record])
    tokens = batch.attention_mask.sum().item()
    assert tokens == all_lengths[longest_index] >= 609, tokens
    markers = encoder.encode_batch(batch)
    print(f"完整前向通过：{record['id']}，{tokens} tokens，向量 {tuple(markers.shape)}")
    return train_lengths, validation_lengths


def build_targets(records, from_index, to_index):
    scope_targets = torch.tensor(
        [record["target"]["is_rd"] for record in records], dtype=torch.float32
    )
    transition_targets = torch.full(
        (len(records), len(from_index)), IGNORE_INDEX, dtype=torch.long
    )
    for index, record in enumerate(records):
        target = record["target"]
        route = target["plan"]
        assert target["is_rd"] is bool(route) and len(route) == len(set(route))
        if route:
            for current, next_tool in zip((START, *route), (*route, STOP), strict=True):
                transition_targets[index, from_index[current]] = to_index[next_tool]
    return scope_targets, transition_targets


def compute_batch_losses(gate, route_head, vectors, scope_targets, transition_targets):
    scope_logits = gate(vectors[:, 0]).squeeze(-1)
    scope_loss = F.binary_cross_entropy_with_logits(scope_logits, scope_targets)
    active = transition_targets != IGNORE_INDEX
    active_count = int(active.sum())
    route_loss = None
    if active_count:
        route_loss = F.cross_entropy(route_head(vectors)[active], transition_targets[active])
    return scope_loss, route_loss, active_count


def train_heads(vectors, records, from_index, to_index, *, batch_size, epochs, learning_rate, seed):
    """Fit the heads on cached, frozen encoder vectors in JSONL order."""
    if not records or vectors.shape[:2] != (len(records), len(to_index) + 1):
        raise ValueError("训练向量须与样本及候选工具一一对应。")
    scope_targets, transition_targets = build_targets(records, from_index, to_index)

    torch.manual_seed(seed)
    hidden_size = vectors.shape[-1]
    gate = nn.Linear(hidden_size, 1)
    route_head = TransitionHead(hidden_size)
    heads = nn.ModuleList([gate, route_head])
    optimizer = torch.optim.AdamW(heads.parameters(), lr=learning_rate)
    shuffle_rng = torch.Generator().manual_seed(seed)
    print(f"只更新两个头的 {sum(parameter.numel() for parameter in heads.parameters()):,} 个参数")

    for epoch in range(1, epochs + 1):
        scope_sum = route_sum = 0.0
        transition_count = 0
        for indices in torch.randperm(len(records), generator=shuffle_rng).split(batch_size):
            scope_loss, route_loss, active_count = compute_batch_losses(
                gate, route_head, vectors[indices], scope_targets[indices],
                transition_targets[indices],
            )
            loss = scope_loss
            if route_loss is not None:
                loss = loss + route_loss
                route_sum += route_loss.item() * active_count
                transition_count += active_count

            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            optimizer.step()
            scope_sum += scope_loss.item() * len(indices)

        route_report = f"{route_sum / transition_count:.4f}" if transition_count else "n/a"
        print(
            f"Epoch {epoch:02d}/{epochs}: is_rd loss={scope_sum / len(records):.4f}, "
            f"route loss={route_report}",
            flush=True,
        )
    return heads


@torch.no_grad()
def evaluate_heads(encoder, heads, vectors, records, expected_history_pairs):
    gate, route_head = heads.eval()
    gate_predictions = (gate(vectors[:, 0]).squeeze(-1) >= 0).tolist()
    predictions = [
        {"is_rd": is_rd, "plan": encoder.decode_route(matrix) if is_rd else []}
        for is_rd, matrix in zip(gate_predictions, route_head(vectors), strict=True)
    ]
    gold = [record["target"] for record in records]
    exact = [prediction == target for prediction, target in zip(predictions, gold, strict=True)]
    positives = [index for index, target in enumerate(gold) if target["is_rd"]]
    assert len(positives) == 375

    groups = defaultdict(list)
    for index, record in enumerate(records):
        groups[(record["scenario_id"], record["input"]["query"])].append(index)

    pairs = []
    for indices in groups.values():
        if len(indices) != 2:
            continue
        left, right = indices
        left_record, right_record = records[left], records[right]
        if (
            left_record["session_id"] != right_record["session_id"]
            and left_record["input"]["history"] != right_record["input"]["history"]
            and gold[left]["is_rd"] and gold[right]["is_rd"]
            and gold[left]["plan"] != gold[right]["plan"]
        ):
            pairs.append((left, right))
    assert len(pairs) == expected_history_pairs == 20

    scope_correct = sum(
        pred == target["is_rd"] for pred, target in zip(gate_predictions, gold, strict=True)
    )
    return {
        "is_rd 准确率": (scope_correct, len(records)),
        "完整有序路线准确率（研发正例）": (sum(exact[index] for index in positives), len(positives)),
        "历史对照双正确率": (sum(exact[left] and exact[right] for left, right in pairs), len(pairs)),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, default=Path.home() / "models" / "GLiNER2.5-Decide")
    parser.add_argument("--data-dir", type=Path, default=ROOT / "orchestration_pilot_v1")
    parser.add_argument("--catalog", type=Path, default=ROOT / "orchestration_tools.json")
    parser.add_argument("--output", type=Path, default=ROOT / "runs/orchestration-pilot-v1/heads.pt")
    parser.add_argument("--encoder-device", choices=("auto", "mps", "cpu"), default="auto")
    parser.add_argument("--encode-batch-size", type=int, default=8)
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--epochs", type=int, default=10)
    parser.add_argument("--learning-rate", type=float, default=1e-3)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)
    if min(args.batch_size, args.encode_batch_size, args.epochs) < 1:
        parser.error("批大小和训练轮数必须是正整数。")
    if not math.isfinite(args.learning_rate) or args.learning_rate <= 0:
        parser.error("学习率必须是有限正数。")

    audit, train_records, validation_records = read_pilot_data(args.data_dir)
    torch.set_num_threads(4)
    torch.manual_seed(args.seed)
    device = resolve_encoder_device(args.encoder_device)
    encoder = PilotEncoder(args.model_dir, args.catalog, device)
    print(f"编码设备：{device}；原模型可训练参数：0", flush=True)
    print(
        f"训练 {len(train_records)} 条，验证 {len(validation_records)} 条，"
        f"候选工具 {len(encoder.tool_labels)} 个",
        flush=True,
    )
    train_lengths, validation_lengths = preflight_inputs(encoder, train_records, validation_records)
    train_vectors = encode_split(
        encoder, "训练编码", train_records, train_lengths, batch_size=args.encode_batch_size
    )
    validation_vectors = encode_split(
        encoder, "验证编码", validation_records, validation_lengths, batch_size=args.encode_batch_size
    )
    heads = train_heads(
        train_vectors, train_records, encoder.from_index, encoder.to_index,
        batch_size=args.batch_size, epochs=args.epochs, learning_rate=args.learning_rate,
        seed=args.seed,
    )
    metrics = evaluate_heads(
        encoder, heads, validation_vectors, validation_records,
        audit["splits"]["validation"]["contrast_pairs"]["history"],
    )
    for name, (correct, total) in metrics.items():
        print(f"{name}: {correct}/{total} = {correct / total:.1%}")
    save_heads(args.output, encoder, heads)
    print(f"已保存两个头：{args.output}")


if __name__ == "__main__":
    main()
