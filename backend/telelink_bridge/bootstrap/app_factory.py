from __future__ import annotations

import os
from typing import Any

from fastapi import FastAPI

from ..api.routers import config_meta_router, control_router, health_router, observe_router
from ..api.ws import camera_ws_router, navigation_ws_router, observe_ws_router, robot_ws_router
from .container import AppContainer, build_container
from .lifespan import build_lifespan


def create_app(
    *,
    config_path: str | None = None,
    config_profile: str | None = None,
    config: Any = None,
    ros_bridge: Any = None,
    observe_service: Any = None,
    camera_service: Any = None,
    manage_ros_bridge: bool = True,
    manage_observe_service: bool = True,
    manage_camera_service: bool = True,
    manage_map_service: bool = True,
    manage_tf_service: bool = True,
    container: AppContainer | None = None,
) -> FastAPI:
    app_container = container or build_container(
        config_path=config_path or os.getenv("TELELINK_CONFIG"),
        config_profile=config_profile,
        config=config,
        ros_bridge=ros_bridge,
        observe_service=observe_service,
        camera_service=camera_service,
    )
    app = FastAPI(
        title="Telelink Bridge",
        lifespan=build_lifespan(
            container=app_container,
            manage_ros_bridge=manage_ros_bridge,
            manage_observe_service=manage_observe_service,
            manage_camera_service=manage_camera_service,
            manage_map_service=manage_map_service,
            manage_tf_service=manage_tf_service,
        ),
    )
    app_container.attach_legacy_state(app)
    app.include_router(health_router)
    app.include_router(config_meta_router)
    app.include_router(control_router)
    app.include_router(observe_router)
    app.include_router(robot_ws_router)
    app.include_router(observe_ws_router)
    app.include_router(camera_ws_router)
    app.include_router(navigation_ws_router)
    return app
