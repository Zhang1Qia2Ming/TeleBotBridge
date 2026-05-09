from __future__ import annotations

import os

import uvicorn

from .bootstrap import create_app
from .shared.config import PROFILE_ENV_VAR, load_config


def run() -> None:
    config_path = os.getenv("TELELINK_CONFIG")
    config_profile = os.getenv(PROFILE_ENV_VAR)
    config = load_config(config_path, profile=config_profile)
    app = create_app(config=config)
    uvicorn.run(app, host=config.server.host, port=config.server.port)


if __name__ == "__main__":
    run()
