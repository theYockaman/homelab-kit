"""Every setup task, by id. Add a task: write its class in one of these modules and list it in that module's
``TASKS``."""

from __future__ import annotations

from homelab_kit.features.tasks.catalog import files, media, network, system
from homelab_kit.features.tasks.catalog.base import Task

GROUPS = ("System", "Media", "Files", "Network")
TASKS: dict[str, Task] = {task.id: task for module in (system, media, files, network) for task in module.TASKS}


def get(task_id: str) -> Task:
    """One task; KeyError when there's no such task."""
    return TASKS[task_id]
