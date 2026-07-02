"""Provider abstraction: one interface over many text/image model providers.

Providers raise the typed errors in ``app.errors`` so the queue can classify failures at the
provider boundary. Adding a provider = implement the Protocol + register a factory below.
"""
from __future__ import annotations

from typing import Protocol, runtime_checkable

from app.config import Settings
from app.models import ImageRequest, ImageResult, TextRequest, TextResult


@runtime_checkable
class TextProvider(Protocol):
    name: str

    async def generate_text(self, req: TextRequest) -> TextResult: ...


@runtime_checkable
class ImageProvider(Protocol):
    name: str

    async def generate_image(self, req: ImageRequest) -> ImageResult: ...


class ProviderRegistry:
    """Holds the configured text/image providers for the process."""

    def __init__(self, text: TextProvider, image: ImageProvider):
        self.text = text
        self.image = image


def build_registry(settings: Settings) -> ProviderRegistry:
    """Construct providers from config. Real providers are imported lazily so the mock demo
    never needs their dependencies or keys."""
    from app.providers.mock import MockImageProvider, MockTextProvider

    # Text
    if settings.text_provider == "mock":
        text: TextProvider = MockTextProvider(settings)
    elif settings.text_provider == "claude":
        from app.providers.claude import ClaudeTextProvider  # optional, real

        text = ClaudeTextProvider(settings)
    else:
        raise ValueError(f"unknown TEXT_PROVIDER: {settings.text_provider!r}")

    # Image (mock-only ships; real slot documented as an extension point)
    if settings.image_provider == "mock":
        image: ImageProvider = MockImageProvider(settings)
    else:
        raise ValueError(f"unknown IMAGE_PROVIDER: {settings.image_provider!r}")

    return ProviderRegistry(text=text, image=image)
