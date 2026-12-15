"""Routing modes (architecture section 8.2)."""

from enum import StrEnum


class AIMode(StrEnum):
    """Which providers a task may use.

    ``LOCAL_ONLY`` routers are built without a cloud provider. ``CLOUD_ONLY`` is used
    only after the user's consent.
    """

    LOCAL_ONLY = "local_only"
    PREFER_LOCAL = "prefer_local"
    PREFER_CLOUD = "prefer_cloud"
    CLOUD_ONLY = "cloud_only"
