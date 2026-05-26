from __future__ import annotations

import asyncio
import logging
from typing import Any

from ..shared.exceptions import BridgeError
from .command_adapter import CommandAdapter
from .control_query_service import ControlQueryService
from .models import PolicySwitchCommand, PublishCommand, RobotStartCommand, WalkVelocityCommand
from .ros_bridge import RosBridge
from .state_store import StateStore

LOGGER = logging.getLogger(__name__)


class CommandService:
    def __init__(
        self,
        command_adapter: CommandAdapter,
        store: StateStore,
        ros_bridge: RosBridge,
        query_service: ControlQueryService,
        robot_launcher: Any = None,
    ) -> None:
        self._command_adapter = command_adapter
        self._store = store
        self._ros_bridge = ros_bridge
        self._query_service = query_service
        self._robot_launcher = robot_launcher

    def validate_command(self, command: PublishCommand) -> dict[str, object]:
        current_shadow = self._store.get_command_shadow()
        next_shadow = self._command_adapter.apply_publish_command(command, current_shadow)
        return {
            "status": "valid",
            "request_id": command.request_id,
            "mode": command.mode,
            "preview": self._command_adapter.to_systemcmd_preview(next_shadow),
        }

    def publish_command(self, command: PublishCommand) -> dict[str, object]:
        current_shadow = self._store.get_command_shadow()
        next_shadow = self._command_adapter.apply_publish_command(command, current_shadow)
        stamp = self._ros_bridge.publish_shadow(next_shadow)
        self._store.set_command_shadow(next_shadow)
        return {
            "type": "cmd_ack",
            "request_id": command.request_id,
            "status": "published",
            "stamp": stamp,
        }

    async def switch_policy(self, command: PolicySwitchCommand) -> dict[str, object]:
        result = await asyncio.to_thread(
            self._ros_bridge.switch_policy, command.policy_name, command.policy_context
        )
        control_state = self._query_service.get_control_state()
        ack = {
            "type": "policy_ack",
            "request_id": command.request_id,
            "status": result["status"],
            "policy_name": result["policy_name"],
            "reply": result["reply"],
            "message": result["message"],
            "queue_position": result.get("queue_position", 0),
            "current_policy": control_state.get("current_policy"),
            "pending_policy": control_state.get("pending_policy"),
        }
        if result["status"] == "error":
            ack["error"] = {"code": result["code"], "message": result["message"]}
        return ack

    def set_walk_velocity(self, command: WalkVelocityCommand) -> dict[str, object]:
        result = self._ros_bridge.set_walk_velocity(command.vx, command.vy, command.vz, command.mode)
        ack = {
            "type": "walk_ack",
            "request_id": command.request_id,
            "status": "accepted",
            "mode": result["mode"],
            "hold_active": result["hold_active"],
            "current_policy": result["current_policy"],
            "walk_velocity": result["walk_velocity"],
        }
        if "timeout_sec" in result:
            ack["timeout_sec"] = result["timeout_sec"]
        return ack

    @property
    def adapter(self) -> CommandAdapter:
        return self._command_adapter

    @property
    def store(self) -> StateStore:
        return self._store

    async def safe_switch_policy(self, command: PolicySwitchCommand) -> dict[str, object]:
        try:
            return await self.switch_policy(command)
        except BridgeError as exc:
            return {
                "type": "policy_ack",
                "request_id": command.request_id,
                "status": "error",
                "error": {"code": exc.code, "message": str(exc)},
            }
        except Exception as exc:
            LOGGER.exception("Failed to switch policy")
            return {
                "type": "policy_ack",
                "request_id": command.request_id,
                "status": "error",
                "error": {"code": "policy_switch_failed", "message": str(exc)},
            }

    def safe_publish_command(self, command: PublishCommand) -> dict[str, object]:
        try:
            return self.publish_command(command)
        except BridgeError as exc:
            return {
                "type": "cmd_ack",
                "request_id": command.request_id,
                "status": "error",
                "error": {"code": exc.code, "message": str(exc)},
            }
        except Exception as exc:
            LOGGER.exception("Failed to publish command")
            return {
                "type": "cmd_ack",
                "request_id": command.request_id,
                "status": "error",
                "error": {"code": "publish_failed", "message": str(exc)},
            }

    def safe_set_walk_velocity(self, command: WalkVelocityCommand) -> dict[str, object]:
        try:
            return self.set_walk_velocity(command)
        except BridgeError as exc:
            return {
                "type": "walk_ack",
                "request_id": command.request_id,
                "status": "error",
                "mode": command.mode,
                "error": {"code": exc.code, "message": str(exc)},
            }
        except Exception as exc:
            LOGGER.exception("Failed to update walk velocity")
            return {
                "type": "walk_ack",
                "request_id": command.request_id,
                "status": "error",
                "mode": command.mode,
                "error": {"code": "walk_velocity_failed", "message": str(exc)},
            }

    async def start_robot(self, command: RobotStartCommand) -> dict[str, object]:
        if self._robot_launcher is None:
            raise BridgeError("Robot launcher is not configured", code="launcher_not_configured")

        status = await asyncio.to_thread(self._robot_launcher.start)
        if status.get("error"):
            raise BridgeError(status["error"], code="launcher_failed")

        return {
            "type": "robot_ack",
            "request_id": command.request_id,
            "status": "accepted",
            "robot_name": command.robot_name,
        }

    async def stop_robot(self, command: RobotStartCommand) -> dict[str, object]:
        if self._robot_launcher is None:
            raise BridgeError("Robot launcher is not configured", code="launcher_not_configured")

        await asyncio.to_thread(self._robot_launcher.stop)
        status = self._robot_launcher.get_status()

        return {
            "type": "robot_ack",
            "request_id": command.request_id,
            "status": "stopped",
            "robot_name": command.robot_name,
        }

    async def safe_start_robot(self, command: RobotStartCommand) -> dict[str, object]:
        try:
            return await self.start_robot(command)
        except BridgeError as exc:
            return {
                "type": "robot_ack",
                "request_id": command.request_id,
                "status": "error",
                "robot_name": command.robot_name,
                "error": {"code": exc.code, "message": str(exc)},
            }
        except Exception as exc:
            LOGGER.exception("Failed to start robot")
            return {
                "type": "robot_ack",
                "request_id": command.request_id,
                "status": "error",
                "robot_name": command.robot_name,
                "error": {"code": "start_robot_failed", "message": str(exc)},
            }

    async def safe_stop_robot(self, command: RobotStartCommand) -> dict[str, object]:
        try:
            return await self.stop_robot(command)
        except BridgeError as exc:
            return {
                "type": "robot_ack",
                "request_id": command.request_id,
                "status": "error",
                "robot_name": command.robot_name,
                "error": {"code": exc.code, "message": str(exc)},
            }
        except Exception as exc:
            LOGGER.exception("Failed to stop robot")
            return {
                "type": "robot_ack",
                "request_id": command.request_id,
                "status": "error",
                "robot_name": command.robot_name,
                "error": {"code": "stop_robot_failed", "message": str(exc)},
            }
