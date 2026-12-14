from __future__ import annotations

import runpy
from pathlib import Path

import pytest


def test_standalone_quant_reference_reproduction_without_nexora_imports():
    script = Path(__file__).parents[1] / "tools" / "independent_quant" / "p4_reference_reproduction.py"
    namespace = runpy.run_path(str(script))
    output = namespace["reproduce"]()
    assert output["two_asset_volatility"] == pytest.approx(0.09309493362512627)
    assert output["three_asset_volatility"] == pytest.approx(0.005580467983661091)
