"""Local MLX provider — stub. Real implementation gated on Mac Studio commitment.

First real target: Llama 3.3 70B Instruct Q4 (~42 GB) for pattern generation
under Track B. Mac Studio M4 Max 128 GB unified memory is the floor for
comfortable use. See architecture.md §5.4.
"""

from __future__ import annotations

from typing import AsyncIterator

from .base import Action, DecisionRequest


class MLXProvider:
    name = "mlx"

    def __init__(
        self,
        model_path: str,
        max_tokens: int = 1024,
        device: str = "gpu",
    ) -> None:
        try:
            import mlx_lm  # noqa: F401
        except ImportError as e:
            raise RuntimeError(
                "MLX provider requires mlx-lm. Install with `uv sync --extra mlx`."
            ) from e
        self.model_path = model_path
        self.max_tokens = max_tokens
        self.device = device

    async def decide(self, req: DecisionRequest) -> list[Action]:
        raise NotImplementedError(
            "MLXProvider.decide is gated on Mac Studio commitment. "
            "See architecture.md §5.4."
        )

    async def decide_stream(self, req: DecisionRequest) -> AsyncIterator[Action]:
        raise NotImplementedError(
            "MLXProvider.decide_stream is gated on Mac Studio commitment."
        )
        if False:  # makes this method an async generator at the parser level
            yield
