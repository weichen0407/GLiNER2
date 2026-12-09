from .registry_schema import (
    AttributionFixture,
    CaseWithTarget,
    CoverageFixture,
    DatasetPreview,
    RepairFixture,
    ReviewFixture,
    TrainingFixture,
    VerdictFixture,
)
from .schemas import FixtureInput, FixtureResponse

AGENT_OUTPUTS = {
    'planner': CoverageFixture,
    'author': CaseWithTarget,
    'judge': VerdictFixture,
    'challenger': VerdictFixture,
    'analyst': AttributionFixture,
    'repair': RepairFixture,
    'reviewer': ReviewFixture,
}


def predict_fixture(payload: FixtureInput) -> FixtureResponse:
    plan = ['research'] if 'project_lookup' in payload.history else ['project_lookup', 'research']
    return FixtureResponse(is_rd=True, plan=plan)


def invoke_agent_fixture(agent, payload):
    case_id = payload.case_id
    match agent.role:
        case 'planner':
            return CoverageFixture(behavior='skip_completed_lookup', proposed_cases=2)
        case 'author':
            return CaseWithTarget(case_id=f'{case_id}-{agent.id}', input=payload.input,
                                  target=predict_fixture(payload.input))
        case 'judge' | 'challenger':
            return VerdictFixture(case_id=case_id, verdict='valid', target=predict_fixture(payload.input))
        case 'analyst':
            return AttributionFixture(case_id=case_id, cause='route', trainable=True,
                                      evidence='Fixture contrast: skip lookup when it appears in the history')
        case 'repair':
            return RepairFixture(case_id=case_id, change_one='project_lookup_in_history',
                                 expected_routes=[['research'], ['project_lookup', 'research']])
        case 'reviewer':
            return ReviewFixture(case_id=case_id, result='fixture_only')


def train_fixture(manifest):
    return TrainingFixture(mode='fixture', records=manifest.records, dataset_sha256=manifest.sha256)


def smoke(registry):
    missing_tools = {'inspect_eao_trace', 'build_dataset_manifest'} - registry.tools.keys()
    if missing_tools:
        raise ValueError(f'registry smoke requires tools: {sorted(missing_tools)}')
    case = dict(case_id='skip-lookup-demo', input={
        'query': 'Fetch internal notes if we have not already done that, then check public product pages.',
        'history': ['project_lookup', 'review', 'review'],
    })
    target = {'is_rd': True, 'plan': ['research']}
    split = {'entries': [
        {'scenario_group_id': 'skip-lookup-train', 'split': 'train'},
        {'scenario_group_id': 'skip-lookup-dev', 'split': 'dev'},
    ]}
    tool_inputs = {
        'load_rules': {},
        'load_catalog': {},
        'validate_case': {**case, 'target': target},
        'rebuild_history': {'prior_plans': [
            {'is_rd': True, 'plan': ['project_lookup', 'review']},
            {'is_rd': True, 'plan': ['review']},
        ]},
        'check_split': split,
        'score_plan': {'prediction': target, 'target': target},
        'inspect_eao_trace': case,
        'build_dataset_manifest': split,
    }
    agent_calls = [registry.call_agent(agent.id, case) for agent in registry.agents.values()]
    tool_calls = []
    for tool_id in registry.tools:
        actor = next((agent.id for agent in registry.agents.values() if tool_id in agent.allowed_tools), None)
        if actor is None:
            raise ValueError(f'no agent is allowed to use tool {tool_id!r}')
        tool_calls.append(registry.call_tool(actor, tool_id, tool_inputs[tool_id]))
    outputs = {call['tool_id']: call['output'] for call in tool_calls}
    for tool_id, field in (('validate_case', 'valid'), ('check_split', 'valid'),
                           ('score_plan', 'route_acceptable')):
        if tool_id in outputs and not outputs[tool_id][field]:
            raise ValueError(f'fixture check failed for {tool_id!r}: {outputs[tool_id]}')
    trainer = train_fixture(DatasetPreview.model_validate(outputs['build_dataset_manifest']))
    return {'status': 'passed', 'mode': 'fixture', 'registry_sha256': registry.sha256,
            'agent_calls': agent_calls, 'tool_calls': tool_calls,
            'components': {'eao': outputs['inspect_eao_trace'], 'trainer': trainer.model_dump()}}
