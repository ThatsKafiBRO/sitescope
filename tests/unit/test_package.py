import importlib

import pytest


@pytest.mark.parametrize(
    "module",
    [
        "sitescope",
        "sitescope.core",
        "sitescope.core.rules",
        "sitescope.ports",
        "sitescope.adapters",
        "sitescope.app",
        "sitescope.web",
        "sitescope.profiles",
        "sitescope.config",
        "sitescope.main",
    ],
)
def test_module_is_importable(module: str) -> None:
    importlib.import_module(module)
