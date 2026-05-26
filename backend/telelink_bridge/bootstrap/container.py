from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI

from ..camera import CameraStreamService
from ..navigation import MapService, NavigationCommandService, NavigationPathService, TFService
from ..control import (
    CommandAdapter,
    CommandService,
    ControlQueryService,
    RosBridge,
    StateAdapter,
    StateStore,
)
from ..native_bridge import NativeProcessManager
from ..observe import ObserveService
from ..robot_launcher import M1RobotLauncher
from ..shared.config import load_config
from ..shared.types import AppConfig


@dataclass
class AppContainer:
    config: AppConfig
    command_adapter: CommandAdapter
    state_adapter: StateAdapter
    store: StateStore
    ros_bridge: Any
    observe_service: Any
    camera_service: Any
    control_query_service: ControlQueryService
    command_service: CommandService
    map_service: Any = None
    tf_service: Any = None
    nav_command_service: Any = None
    path_service: Any = None
    native_process_manager: NativeProcessManager | None = None
    robot_launcher: M1RobotLauncher | None = None

    def attach_legacy_state(self, app: FastAPI) -> None:
        app.state.container = self
        app.state.config = self.config
        app.state.command_adapter = self.command_adapter
        app.state.state_adapter = self.state_adapter
        app.state.store = self.store
        app.state.ros_bridge = self.ros_bridge
        app.state.observe_service = self.observe_service
        app.state.camera_service = self.camera_service
        app.state.map_service = self.map_service
        app.state.tf_service = self.tf_service
        app.state.nav_command_service = self.nav_command_service
        app.state.path_service = self.path_service
        app.state.control_query_service = self.control_query_service
        app.state.command_service = self.command_service
        app.state.native_process_manager = self.native_process_manager


def build_container(
    *,
    config_path: str | None = None,
    config_profile: str | None = None,
    config: AppConfig | None = None,
    ros_bridge: Any = None,
    observe_service: Any = None,
    camera_service: Any = None,
    map_service: Any = None,
    tf_service: Any = None,
    nav_command_service: Any = None,
    path_service: Any = None,
) -> AppContainer:
    app_config = config if config is not None else load_config(config_path, profile=config_profile)
    command_adapter = CommandAdapter(app_config)
    state_adapter = StateAdapter(app_config)
    store = StateStore(command_adapter.build_initial_shadow())
    bridge = ros_bridge or RosBridge(app_config, state_adapter, store)
    query_service = ControlQueryService(app_config, command_adapter, bridge)

    native_mgr: NativeProcessManager | None = None
    if app_config.native.enabled:
        native_mgr = NativeProcessManager(app_config)

    robot_launcher: M1RobotLauncher | None = None
    if app_config.robot_launcher.enabled:
        robot_launcher = M1RobotLauncher(app_config.robot_launcher)

    command_service = CommandService(command_adapter, store, bridge, query_service, robot_launcher=robot_launcher)
    observe = observe_service or ObserveService(app_config)
    camera = camera_service or CameraStreamService(app_config)
    map_svc = map_service or MapService(app_config)
    tf_svc = tf_service or TFService(app_config)
    nav_cmd_svc = nav_command_service or NavigationCommandService(app_config)
    path_svc = path_service or NavigationPathService(app_config)

    return AppContainer(
        config=app_config,
        command_adapter=command_adapter,
        state_adapter=state_adapter,
        store=store,
        ros_bridge=bridge,
        observe_service=observe,
        camera_service=camera,
        map_service=map_svc,
        tf_service=tf_svc,
        nav_command_service=nav_cmd_svc,
        path_service=path_svc,
        control_query_service=query_service,
        command_service=command_service,
        native_process_manager=native_mgr,
        robot_launcher=robot_launcher,
    )


def get_container(app: FastAPI) -> AppContainer:
    container: AppContainer = app.state.container
    state = app.state
    changed = False

    if getattr(state, "command_adapter", container.command_adapter) is not container.command_adapter:
        container.command_adapter = state.command_adapter
        changed = True
    if getattr(state, "state_adapter", container.state_adapter) is not container.state_adapter:
        container.state_adapter = state.state_adapter
    if getattr(state, "store", container.store) is not container.store:
        container.store = state.store
        changed = True
    if getattr(state, "ros_bridge", container.ros_bridge) is not container.ros_bridge:
        container.ros_bridge = state.ros_bridge
        changed = True
    if getattr(state, "observe_service", container.observe_service) is not container.observe_service:
        container.observe_service = state.observe_service
    if getattr(state, "nav_command_service", container.nav_command_service) is not container.nav_command_service:
        container.nav_command_service = state.nav_command_service
    if getattr(state, "path_service", container.path_service) is not container.path_service:
        container.path_service = state.path_service
    if getattr(state, "native_process_manager", container.native_process_manager) is not container.native_process_manager:
        container.native_process_manager = state.native_process_manager
    if getattr(state, "robot_launcher", container.robot_launcher) is not container.robot_launcher:
        container.robot_launcher = state.robot_launcher

    if changed:
        container.control_query_service = ControlQueryService(
            container.config, container.command_adapter, container.ros_bridge
        )
        container.command_service = CommandService(
            container.command_adapter,
            container.store,
            container.ros_bridge,
            container.control_query_service,
            robot_launcher=container.robot_launcher,
        )
        state.control_query_service = container.control_query_service
        state.command_service = container.command_service

    return container
