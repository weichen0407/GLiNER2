from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from .store import RunStore


class GraphState(TypedDict, total=False):
    run_id: str
    manifest_sha256: str
    phase: str
    status: str
    input_ref: dict
    output_ref: dict
    review_action: str


def build_graph(store: RunStore, checkpointer):
    def prepare(state: GraphState):
        fixture = store.fixture(state['manifest_sha256'])
        input_ref = store.write_artifact('fixture-input', fixture.input.model_dump())
        store.event('prepare', 'run_prepared', {
            'run_id': state['run_id'], 'manifest_sha256': state['manifest_sha256'], 'input_ref': input_ref,
        })
        return {'phase': 'prepare', 'status': 'running', 'input_ref': input_ref}

    def before_review(state: GraphState):
        action = interrupt({'phase': 'before', 'node': 'execute_fixture', 'ref': state['input_ref']})
        return {'phase': 'before_review', 'review_action': action}

    def execute_fixture(state: GraphState):
        store.read_artifact(state['input_ref'])
        fixture = store.fixture(state['manifest_sha256'])
        output_ref = store.write_artifact('fixture-output', fixture.response.model_dump())
        store.event('execute_fixture', 'fixture_executed', {
            'input_ref': state['input_ref'], 'output_ref': output_ref,
        })
        return {'phase': 'execute_fixture', 'output_ref': output_ref}

    def after_review(state: GraphState):
        action = interrupt({'phase': 'after', 'node': 'execute_fixture', 'ref': state['output_ref']})
        return {'phase': 'after_review', 'review_action': action}

    def finish(state: GraphState):
        status = 'completed' if state['review_action'] == 'approve' else 'rejected'
        store.event('finish', 'run_finished', {'status': status, 'output_ref': state.get('output_ref')})
        return {'phase': 'finish', 'status': status}

    def route_after_input_review(state: GraphState):
        return 'execute_fixture' if state['review_action'] == 'approve' else 'finish'

    builder = StateGraph(GraphState)
    for node in (prepare, before_review, execute_fixture, after_review, finish):
        builder.add_node(node.__name__, node)
    builder.add_edge(START, 'prepare')
    builder.add_edge('prepare', 'before_review')
    builder.add_conditional_edges('before_review', route_after_input_review, ['execute_fixture', 'finish'])
    builder.add_edge('execute_fixture', 'after_review')
    builder.add_edge('after_review', 'finish')
    builder.add_edge('finish', END)
    return builder.compile(checkpointer=checkpointer)
