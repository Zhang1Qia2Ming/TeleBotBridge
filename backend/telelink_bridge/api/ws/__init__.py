from .camera_ws import router as camera_ws_router
from .navigation_ws import router as navigation_ws_router
from .observe_ws import router as observe_ws_router
from .robot_ws import router as robot_ws_router

__all__ = ["camera_ws_router", "navigation_ws_router", "observe_ws_router", "robot_ws_router"]
