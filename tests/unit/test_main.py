from fastapi import FastAPI

from sitescope.config import Settings
from sitescope.main import build_app


def test_build_app_returns_app_carrying_the_given_settings() -> None:
    settings = Settings(_env_file=None, llm="mock")

    app = build_app(settings)

    assert isinstance(app, FastAPI)
    assert app.state.settings is settings
