#!/usr/bin/env python3
"""Print the Evidence Pack GhostTrace would hand to the AI.
No AI call and no API key needed. Run from the repository root:
    python .ghosttrace/show_evidence.py
"""
import importlib.util
import os

here = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("agent", os.path.join(here, "agent.py"))
agent = importlib.util.module_from_spec(spec)
spec.loader.exec_module(agent)

if not agent.base_ref_exists():
    raise SystemExit(agent.BASE_REF_HELP)
print(agent.build_evidence_pack())
