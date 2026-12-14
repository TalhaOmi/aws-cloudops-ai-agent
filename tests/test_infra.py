"""Static checks that the SAM template, ASL file and Python handlers agree with each other."""
import importlib
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


class CfnLoader(yaml.SafeLoader):
    pass


def _tag(loader, suffix, node):
    if isinstance(node, yaml.ScalarNode):
        return {suffix: loader.construct_scalar(node)}
    if isinstance(node, yaml.SequenceNode):
        return {suffix: loader.construct_sequence(node)}
    return {suffix: loader.construct_mapping(node)}


CfnLoader.add_multi_constructor("!", _tag)


def template():
    return yaml.load((ROOT / "infrastructure" / "template.yaml").read_text(), Loader=CfnLoader)


def functions(t):
    return {k: v for k, v in t["Resources"].items() if v["Type"] == "AWS::Serverless::Function"}


def test_every_lambda_handler_exists_and_is_callable():
    for name, res in functions(template()).items():
        module, fn = res["Properties"]["Handler"].rsplit(".", 1)
        assert callable(getattr(importlib.import_module(module), fn)), name


def test_state_machine_substitutions_match_asl_placeholders():
    t = template()
    sm = t["Resources"]["InvestigationStateMachine"]["Properties"]
    asl = (ROOT / "infrastructure" / sm["DefinitionUri"]).read_text()
    used = {r["Resource"][2:-1] for r in json.loads(asl)["States"].values() if r["Type"] == "Task"}
    assert used == set(sm["DefinitionSubstitutions"])
    # every substitution points to a function that exists in the template
    for arn in sm["DefinitionSubstitutions"].values():
        assert arn["GetAtt"].split(".")[0] in functions(t)


def test_registry_covers_every_task_in_asl():
    from src.workflow.registry import HANDLERS
    from src.workflow.runner import function_name

    asl = json.loads((ROOT / "infrastructure" / "state_machine.asl.json").read_text())
    for s in asl["States"].values():
        if s["Type"] == "Task":
            assert function_name(s["Resource"]) in HANDLERS


def test_functions_have_least_privilege_policies():
    for name, res in functions(template()).items():
        if "Ingest" in name or "GraphRootCause" in name:
            continue  # these touch no AWS resource (the graph step talks to Neo4j over the network), so no IAM policy
        assert res["Properties"].get("Policies"), f"{name} has no explicit policy"


def test_buckets_block_public_access_and_encrypt():
    for name in ("RunbookBucket", "LogBucket"):
        props = template()["Resources"][name]["Properties"]
        assert all(props["PublicAccessBlockConfiguration"].values())
        assert props["BucketEncryption"]


def test_runbook_files_have_ids_matching_simulator_truth():
    from simulator.generate_incidents import SCENARIOS

    ids = {line.split(":", 1)[1].strip() for p in (ROOT / "runbooks").glob("*.md")
           for line in p.read_text().splitlines() if line.startswith("id:")}
    assert {s["runbook"] for s in SCENARIOS.values()} <= ids
