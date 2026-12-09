from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class FixtureInput(Contract):
    query: str = Field(min_length=1)
    history: list[str]


class FixtureResponse(Contract):
    is_rd: bool
    plan: list[str]

    @model_validator(mode='after')
    def check_plan(self):
        if self.is_rd != bool(self.plan) or len(self.plan) != len(set(self.plan)):
            raise ValueError('plan must match is_rd and contain no repeated tools')
        return self


class Fixture(Contract):
    input: FixtureInput
    response: FixtureResponse


class RunConfig(Contract):
    mode: Literal['fixture']
    fixture: Fixture
    registry: str | None = None


class ArtifactRef(Contract):
    name: str = Field(pattern=r'^[a-z][a-z0-9-]*$')
    uri: str
    sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    bytes: int = Field(ge=0)


class AuditDecision(Contract):
    decision_id: str = Field(pattern=r'^[A-Za-z0-9][A-Za-z0-9_-]{0,95}$')
    gate_id: str = Field(min_length=1)
    checkpoint_id: str = Field(min_length=1)
    packet_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    reviewer: str = Field(min_length=1)
    action: Literal['approve', 'hold', 'reject']
    reason: str | None = None


class AuditGate(Contract):
    gate_id: str
    checkpoint_id: str
    interrupt_id: str
    phase: Literal['before', 'after']
    node: Literal['execute_fixture']
    packet_sha256: str
    packet: ArtifactRef
    allowed_actions: list[Literal['approve', 'hold', 'reject']]
