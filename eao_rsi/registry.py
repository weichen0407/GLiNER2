from hashlib import sha256
from pathlib import Path

import yaml

from .registry_fixture import AGENT_OUTPUTS, invoke_agent_fixture, predict_fixture
from .registry_schema import AgentFixtureInput, RegistryConfig
from .registry_tools import TOOL_BINDINGS, FrozenReference, make_context
from .schemas import RunConfig
from .store import json_bytes

REQUIRED_REFERENCES = {'dataset_rules', 'pilot_design', 'tool_catalog', 'pilot_audit'}


def index_by_id(entries, kind):
    indexed = {}
    for entry in entries:
        if entry.id in indexed:
            raise ValueError(f'duplicate {kind} ID: {entry.id!r}')
        indexed[entry.id] = entry
    return indexed


def require(index, key, kind):
    if key not in index:
        raise ValueError(f'unknown {kind}: {key!r}')
    return index[key]


class Registry:
    def __init__(self, config: RegistryConfig, reference_root: Path):
        self.agents = index_by_id(config.agents, 'agent')
        self.tools = index_by_id(config.tools, 'tool')
        self.skills = index_by_id(config.skills, 'skill')
        self.prompts = index_by_id(config.prompts, 'prompt')
        reference_specs = index_by_id(config.references, 'reference')
        self.validate_bindings(reference_specs)
        self.references = self.freeze_references(reference_specs, reference_root.resolve())
        self.context = make_context(self.references, predict_fixture)
        self.reference_manifest = [
            {'id': reference_id, 'path': frozen.path, 'sha256': frozen.sha256, 'bytes': len(frozen.content)}
            for reference_id, frozen in self.references.items()
        ]
        self.sha256 = sha256(json_bytes({
            'config': config.model_dump(mode='json'), 'references': self.reference_manifest,
        })).hexdigest()

    @classmethod
    def load(cls, config_path: Path, reference_root: Path):
        raw = yaml.safe_load(config_path.read_text(encoding='utf-8'))
        if isinstance(raw, dict) and 'registry' in raw:
            filename = RunConfig.model_validate(raw).registry
            if not filename or Path(filename).name != filename or filename in {'.', '..'}:
                raise ValueError('registry filename must be beside the fixture config')
            raw = yaml.safe_load((config_path.parent / filename).read_text(encoding='utf-8'))
        return cls(RegistryConfig.model_validate(raw), reference_root)

    def validate_bindings(self, reference_specs):
        missing = REQUIRED_REFERENCES - reference_specs.keys()
        if missing:
            raise ValueError(f'missing required references: {sorted(missing)}')
        for tool in self.tools.values():
            binding = require(TOOL_BINDINGS, tool.id, 'tool implementation')
            expected = (binding.input_schema.__name__, binding.output_schema.__name__)
            if (tool.input_schema, tool.output_schema) != expected:
                raise ValueError(f'tool {tool.id!r} schema mismatch: expected {expected}')
            if tool.mode != binding.mode:
                raise ValueError(f'tool {tool.id!r} mode mismatch: expected {binding.mode!r}')

        known_outputs = {schema.__name__ for schema in AGENT_OUTPUTS.values()}
        for skill in self.skills.values():
            for tool_id in skill.required_tools:
                require(self.tools, tool_id, 'tool')
            for ref_id in skill.references:
                require(reference_specs, ref_id, 'reference')
            if skill.output_schema not in known_outputs:
                raise ValueError(f'skill {skill.id!r} has unknown output schema {skill.output_schema!r}')

        for agent in self.agents.values():
            expected = (AgentFixtureInput.__name__, AGENT_OUTPUTS[agent.role].__name__)
            if (agent.input_schema, agent.output_schema) != expected:
                raise ValueError(f'agent {agent.id!r} schema mismatch: expected {expected}')
            prompt = require(self.prompts, agent.prompt_id, 'prompt')
            if prompt.role != agent.role:
                raise ValueError(f'agent {agent.id!r} uses a prompt for role {prompt.role!r}')
            for tool_id in agent.allowed_tools:
                require(self.tools, tool_id, 'tool')
            for skill_id in agent.skills:
                skill = require(self.skills, skill_id, 'skill')
                if skill.output_schema != agent.output_schema:
                    raise ValueError(f'agent {agent.id!r} and skill {skill_id!r} have a schema mismatch')
                denied = set(skill.required_tools) - set(agent.allowed_tools)
                if denied:
                    raise ValueError(f'skill {skill_id!r} requires tools not allowed for {agent.id!r}: {sorted(denied)}')

    @staticmethod
    def freeze_references(specs, root):
        frozen = {}
        for spec in specs.values():
            relative = Path(spec.path)
            path = (root / relative).resolve()
            if relative.is_absolute() or not path.is_relative_to(root):
                raise ValueError(f'reference {spec.id!r} must be inside the reference root')
            if not path.is_file():
                raise ValueError(f'reference {spec.id!r} does not exist: {spec.path}')
            content = path.read_bytes()
            frozen[spec.id] = FrozenReference(spec.path, content, sha256(content).hexdigest())
        return frozen

    def describe(self):
        return {
            'status': 'valid', 'mode': 'fixture', 'registry_sha256': self.sha256,
            'agents': [agent.model_dump(mode='json') for agent in self.agents.values()],
            'tools': [tool.model_dump() for tool in self.tools.values()],
            'skills': [skill.model_dump() for skill in self.skills.values()],
            'prompts': [prompt.model_dump() for prompt in self.prompts.values()],
            'references': self.reference_manifest,
            'eao_catalog_tool_ids': [tool.id for tool in self.context.catalog.tools],
        }

    def call_agent(self, agent_id, payload):
        agent = require(self.agents, agent_id, 'agent')
        data = AgentFixtureInput.model_validate(payload)
        output = AGENT_OUTPUTS[agent.role].model_validate(invoke_agent_fixture(agent, data).model_dump())
        return {'agent_id': agent.id, 'role': agent.role, 'provider': agent.provider, 'model_id': agent.model_id,
                'prompt_id': agent.prompt_id, 'input': data.model_dump(), 'output': output.model_dump()}

    def call_tool(self, agent_id, tool_id, payload):
        agent = require(self.agents, agent_id, 'agent')
        tool = require(self.tools, tool_id, 'tool')
        if tool_id not in agent.allowed_tools:
            raise ValueError(f'tool {tool_id!r} is not allowed for agent {agent_id!r}')
        binding = TOOL_BINDINGS[tool_id]
        data = binding.input_schema.model_validate(payload)
        output = binding.output_schema.model_validate(binding.handler(self.context, data).model_dump())
        return {'agent_id': agent_id, 'tool_id': tool_id, 'version': tool.version, 'mode': tool.mode,
                'input': data.model_dump(), 'output': output.model_dump()}
