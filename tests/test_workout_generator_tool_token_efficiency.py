"""Wire guidance must keep the original policy and executable constraints."""
import copy
import json

from workout_generator_pkg import api_client, planning_tools
from test_workout_generator_planning_tools import planning_case


def test_repeated_scope_guidance_references_are_resolvable_without_mutating_the_tool():
    equipment, *_ = planning_case()
    tool = planning_tools.workout_requirements_tool(equipment)
    schema = api_client._strict_wire_schema(tool['function']['parameters'])
    tool['function']['parameters'] = schema
    original = copy.deepcopy(tool)
    compact, = api_client._compact_tool_descriptions([tool])
    assert tool == original
    assert api_client._strict_schema_compatible(compact['function']['parameters'])
    assert len(json.dumps(compact)) < len(json.dumps(original))

    # Restore each exact string and verify schema equality, including descriptions.
    labels = {}

    def restore(node):
        if isinstance(node, list):
            for item in node:
                restore(item)
        elif isinstance(node, dict):
            description = node.get('description')
            if isinstance(description, str):
                if description.startswith('[G'):
                    label, text = description.split(' ', 1)
                    assert label not in labels
                    labels[label] = text
                    node['description'] = text
                elif description.startswith('See [G'):
                    node['description'] = labels[description[4:-1]]
            for child in node.values():
                restore(child)

    restore(compact)
    assert 'Coverage key, or null for all exercises to which this rule applies.' in labels.values()
    assert compact == original


def test_objective_guidance_covers_every_supported_preference_and_exact_relative_metrics():
    equipment, *_ = planning_case()
    schema = planning_tools.workout_requirements_tool(equipment)['function']['parameters']
    order = schema['properties']['objectiveOrder']
    guidance = order['description']
    for name in order['items']['enum']:
        assert ('goal_tier_N' if name.startswith('goal_tier_') else name) in guidance
    assert 'max(0,max(F*s-W))/((F-1)*W)' in guidance
    assert 'sum(f*abs(F*s-W))/(2*(F-1)*W)' in guidance
    assert 'F=sum(f), W=sum(f*s)' in guidance
    assert 'upward to 0.001 before averaging' in guidance
