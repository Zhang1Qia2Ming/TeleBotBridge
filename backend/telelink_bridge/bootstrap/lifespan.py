from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI

from .container import AppContainer


def build_lifespan(
    *,
    container: AppContainer,
    manage_ros_bridge: bool,
    manage_observe_service: bool,
    manage_camera_service: bool = True,
    manage_map_service: bool = True,
    manage_tf_service: bool = True,
    manage_nav_command_service: bool = True,
    manage_path_service: bool = True,
):
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        native_mgr = container.native_process_manager
        robot_launcher = container.robot_launcher

        # Start native C++ process first (if enabled)
        # It must be ready before ROS bridge starts because in later phases
        # the C++ process may take over ROS subscriptions.
        if native_mgr is not None:
            connected = native_mgr.start()
            if not connected:
                import logging
                LOGGER = logging.getLogger(__name__)
                LOGGER.warning(
                    "Native C++ process failed to start. "
                    "Falling back to pure Python backend."
                )

        if manage_ros_bridge:
            container.ros_bridge.start()
        if manage_observe_service:
            container.observe_service.start()
        if manage_camera_service:
            container.camera_service.start()
        if manage_map_service:
            container.map_service.start()
        if manage_tf_service:
            container.tf_service.start()
        if manage_nav_command_service:
            container.nav_command_service.start()
        if manage_path_service:
            container.path_service.start()
        try:
            yield
        finally:
            if manage_path_service:
                container.path_service.stop()
            if manage_nav_command_service:
                container.nav_command_service.stop()
            if manage_tf_service:
                container.tf_service.stop()
            if manage_map_service:
                container.map_service.stop()
            if manage_camera_service:
                container.camera_service.stop()
            if manage_observe_service:
                container.observe_service.stop()
            if manage_ros_bridge:
                container.ros_bridge.stop()
            if robot_launcher is not None:
                robot_launcher.stop()
            if native_mgr is not None:
                native_mgr.stop()

    return lifespan
