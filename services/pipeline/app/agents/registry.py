"""Agent registry — binds a task to a provider set + version via a stable agent key.

    agent_key = f"{task}_{text_model}_{image_model}_{version}"

Config-driven and extensible: add an entry to `_AGENTS` (or resolve dynamically from the active
providers, as the default agent does). The resolved key is stored on every task for reproducibility.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.models import TaskRecord
from app.providers import ProviderRegistry


@dataclass
class AgentConfig:
    task: str
    version: str
    agent_key: str
    use_image: bool = True
    text_params: dict[str, Any] = field(default_factory=lambda: {"max_tokens": 400, "temperature": 0.7})


class AgentRegistry:
    def __init__(self, providers: ProviderRegistry, version: str = "v1"):
        self.providers = providers
        self.version = version

    def resolve(self, record: TaskRecord) -> AgentConfig:
        task = record.task or "seo-article"
        agent_key = record.agent_key or self.default_key(task)
        return AgentConfig(task=task, version=self.version, agent_key=agent_key)

    def default_key(self, task: str) -> str:
        return f"{task}_{self.providers.text.name}_{self.providers.image.name}_{self.version}"
