from typing import Annotated, Literal

from pydantic import Field

from .schemas import Contract, FixtureInput, FixtureResponse

Identifier = Annotated[str, Field(pattern=r'^[A-Za-z][A-Za-z0-9_.-]*$')]
AgentRole = Literal['planner', 'author', 'judge', 'challenger', 'analyst', 'repair', 'reviewer']
Split = Literal['train', 'dev', 'target_holdout', 'old_regression']


class AgentBudget(Contract):
    max_calls: int = Field(gt=0)
    max_output_tokens: int = Field(gt=0)


class AgentSpec(Contract):
    id: Identifier
    role: AgentRole
    provider: Literal['fixture']
    model_id: Identifier
    prompt_id: Identifier
    input_schema: Identifier
    output_schema: Identifier
    allowed_tools: list[Identifier]
    skills: list[Identifier] = Field(min_length=1)
    timeout_seconds: int = Field(gt=0)
    max_attempts: int = Field(gt=0)
    budget: AgentBudget


class ToolSpec(Contract):
    id: Identifier
    version: Identifier
    input_schema: Identifier
    output_schema: Identifier
    mode: Literal['local', 'fixture']
    evidence: Literal['input_output']


class SkillSpec(Contract):
    id: Identifier
    version: Identifier
    purpose: str = Field(min_length=1)
    references: list[Identifier] = Field(min_length=1)
    required_tools: list[Identifier]
    output_schema: Identifier


class PromptSpec(Contract):
    id: Identifier
    role: AgentRole


class ReferenceSpec(Contract):
    id: Identifier
    path: str = Field(min_length=1)


class RegistryConfig(Contract):
    schema_version: Literal[1]
    agents: list[AgentSpec] = Field(min_length=1)
    tools: list[ToolSpec] = Field(min_length=1)
    skills: list[SkillSpec] = Field(min_length=1)
    prompts: list[PromptSpec] = Field(min_length=1)
    references: list[ReferenceSpec] = Field(min_length=1)


class EmptyInput(Contract):
    pass


class RulesResult(Contract):
    reference_id: Identifier
    sha256: str
    text: str


class CatalogTool(Contract):
    id: Identifier
    description: str = Field(min_length=1)


class CatalogResult(Contract):
    tools: list[CatalogTool] = Field(min_length=1)


class AgentFixtureInput(Contract):
    case_id: Identifier
    input: FixtureInput


class CaseWithTarget(AgentFixtureInput):
    target: FixtureResponse


class CheckResult(Contract):
    valid: bool
    errors: list[str]


class HistoryInput(Contract):
    prior_plans: list[FixtureResponse]


class HistoryResult(Contract):
    history: list[str]


class SplitEntry(Contract):
    scenario_group_id: Identifier
    split: Split


class SplitInput(Contract):
    entries: list[SplitEntry] = Field(min_length=1)


class SplitResult(Contract):
    valid: bool
    conflicts: list[str]


class ScoreInput(Contract):
    prediction: FixtureResponse
    target: FixtureResponse
    allowed_plans: list[list[str]] = Field(default_factory=list)


class ScoreResult(Contract):
    gate_correct: bool
    canonical_exact: bool
    route_acceptable: bool


class FixtureTrace(AgentFixtureInput):
    mode: Literal['fixture']
    prediction: FixtureResponse


class DatasetPreview(Contract):
    records: int
    scenario_groups: int
    by_split: dict[Split, int]
    sha256: str


class CoverageFixture(Contract):
    behavior: Literal['skip_completed_lookup']
    proposed_cases: int


class VerdictFixture(Contract):
    case_id: Identifier
    verdict: Literal['valid']
    target: FixtureResponse


class AttributionFixture(Contract):
    case_id: Identifier
    cause: Literal['route']
    trainable: bool
    evidence: str


class RepairFixture(Contract):
    case_id: Identifier
    change_one: Literal['project_lookup_in_history']
    expected_routes: list[list[str]]


class ReviewFixture(Contract):
    case_id: Identifier
    result: Literal['fixture_only']


class TrainingFixture(Contract):
    mode: Literal['fixture']
    records: int
    dataset_sha256: str
