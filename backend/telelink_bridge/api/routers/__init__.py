from .config_meta import router as config_meta_router
from .control import router as control_router
from .health import router as health_router
from .observe import router as observe_router

__all__ = ["config_meta_router", "control_router", "health_router", "observe_router"]
