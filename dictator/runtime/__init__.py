"""Runtime primitives shared by service transports and workers."""

from .errors import CanceledError, DependencyError, DictatorError, ProcessingError, ServiceRequestError, ValidationError
from .inflight import InflightLimiter
from .metrics import MetricsRegistry, MetricsSnapshot
from .service_runtime import SpeechExecutionRuntime
from .timeouts import run_with_timeout

__all__ = [
    "CanceledError",
    "DependencyError",
    "DictatorError",
    "InflightLimiter",
    "MetricsRegistry",
    "MetricsSnapshot",
    "SpeechExecutionRuntime",
    "run_with_timeout",
    "ProcessingError",
    "ServiceRequestError",
    "ValidationError",
]
