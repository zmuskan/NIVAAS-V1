"""db/build_local.py must recognise its own ingestion steps, or a rerun re-ingests the dataset."""

import importlib.util
from pathlib import Path

_PATH = Path(__file__).resolve().parents[2] / "db" / "build_local.py"
_spec = importlib.util.spec_from_file_location("build_local", _PATH)
build_local = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_local)


def test_ingestion_steps_are_matched_in_the_build_order():
    matched = [step for step in build_local.CORE_STEPS if build_local.is_ingest_step(step)]
    assert matched == list(build_local.INGEST_STEPS)
