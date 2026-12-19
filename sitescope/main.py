"""Composition root: the only module that chooses and wires adapters."""

from typing import NoReturn

from fastapi import FastAPI

from sitescope.config import Settings


def build_engine(settings: Settings | None = None) -> NoReturn:
    """Build the audit pipeline with the adapters the settings select."""
    # The return type becomes the pipeline once it exists.
    raise NotImplementedError("the audit pipeline is not wired yet")


def build_app(settings: Settings | None = None) -> FastAPI:
    """Build the web application."""
    app = FastAPI(title="SiteScope")
    app.state.settings = settings or Settings()
    return app
