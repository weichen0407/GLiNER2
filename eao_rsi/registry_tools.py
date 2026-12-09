import json
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from hashlib import sha256

from .registry_schema import (
    AgentFixtureInput,
    CaseWithTarget,
    CatalogResult,
    CheckResult,
    DatasetPreview,
    EmptyInput,
    FixtureTrace,
    HistoryInput,
    HistoryResult,
    RulesResult,
    ScoreInput,
    ScoreResult,
    SplitInput,
    SplitResult,
)
from .schemas import Contract, FixtureInput, FixtureResponse
from .store import json_bytes


@dataclass(frozen=True)
class FrozenReference:
    path: str
    content: bytes
    sha256: str


@dataclass(frozen=True)
class ToolContext:
    references: Mapping[str, FrozenReference]
    catalog: CatalogResult
    catalog_ids: frozenset[str]
    predict: Callable[[FixtureInput], FixtureResponse]


@dataclass(frozen=True)
class ToolBinding:
    input_schema: type[Contract]
    output_schema: type[Contract]
    mode: str
    handler: Callable


def load_rules(context, _payload):
    rules = context.references['dataset_rules']
    return RulesResult(reference_id='dataset_rules', sha256=rules.sha256, text=rules.content.decode())


def load_catalog(context, _payload):
    return context.catalog


def validate_case(context, payload):
    unknown = sorted((set(payload.input.history) | set(payload.target.plan)) - context.catalog_ids)
    return CheckResult(valid=not unknown, errors=[f'unknown catalog tool: {tool}' for tool in unknown])


def rebuild_history(context, payload):
    history = [tool for turn in payload.prior_plans for tool in turn.plan]
    unknown = sorted(set(history) - context.catalog_ids)
    if unknown:
        raise ValueError(f'unknown catalog tools in prior plans: {unknown}')
    return HistoryResult(history=history)


def check_split(_context, payload):
    partitions = defaultdict(set)
    for item in payload.entries:
        partitions[item.scenario_group_id].add(item.split)
    conflicts = sorted(group for group in partitions if len(partitions[group]) > 1)
    return SplitResult(valid=not conflicts, conflicts=conflicts)


def score_plan(context, payload):
    acceptable = [payload.target.plan, *payload.allowed_plans]
    for plan in [payload.prediction.plan, *acceptable]:
        unknown = sorted(set(plan) - context.catalog_ids)
        if unknown:
            raise ValueError(f'unknown catalog tools in plan: {unknown}')
    for plan in acceptable:
        FixtureResponse.model_validate({'is_rd': payload.target.is_rd, 'plan': plan})
    gate_correct = payload.prediction.is_rd == payload.target.is_rd
    return ScoreResult(gate_correct=gate_correct, canonical_exact=payload.prediction == payload.target,
                       route_acceptable=gate_correct and payload.prediction.plan in acceptable)


def inspect_eao_trace(context, payload):
    unknown = sorted(set(payload.input.history) - context.catalog_ids)
    if unknown:
        raise ValueError(f'unknown catalog tools in history: {unknown}')
    prediction = context.predict(payload.input)
    return FixtureTrace(mode='fixture', prediction=prediction, **payload.model_dump())


def build_dataset_manifest(context, payload):
    split = check_split(context, payload)
    if not split.valid:
        raise ValueError(f'scenario groups cross splits: {split.conflicts}')
    counts = Counter(entry.split for entry in payload.entries)
    return DatasetPreview(records=len(payload.entries), scenario_groups=len({
        entry.scenario_group_id for entry in payload.entries
    }), by_split=dict(counts), sha256=sha256(json_bytes(payload.model_dump(mode='json'))).hexdigest())


def make_context(references, predict):
    catalog = CatalogResult.model_validate({'tools': json.loads(references['tool_catalog'].content)})
    ids = [tool.id for tool in catalog.tools]
    if len(set(ids)) != len(ids):
        raise ValueError('duplicate EAO catalog tool ID')
    return ToolContext(references, catalog, frozenset(ids), predict)


TOOL_BINDINGS = {
    'load_rules': ToolBinding(EmptyInput, RulesResult, 'local', load_rules),
    'load_catalog': ToolBinding(EmptyInput, CatalogResult, 'local', load_catalog),
    'validate_case': ToolBinding(CaseWithTarget, CheckResult, 'local', validate_case),
    'rebuild_history': ToolBinding(HistoryInput, HistoryResult, 'local', rebuild_history),
    'check_split': ToolBinding(SplitInput, SplitResult, 'local', check_split),
    'score_plan': ToolBinding(ScoreInput, ScoreResult, 'local', score_plan),
    'inspect_eao_trace': ToolBinding(AgentFixtureInput, FixtureTrace, 'fixture', inspect_eao_trace),
    'build_dataset_manifest': ToolBinding(SplitInput, DatasetPreview, 'local', build_dataset_manifest),
}
