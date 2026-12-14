"""Compatibility facade for the NivBot chat service.

The previous implementation answered with keyword-matched, hardcoded sentences.
It has been replaced by the retrieval-grounded pipeline in ``backend.app.rag``
(see docs/05_RAG_ARCHITECTURE.md). This class keeps the old call signature for
any caller that still uses it.
"""

from __future__ import annotations

from typing import Optional, Sequence

from fastapi.concurrency import run_in_threadpool

from backend.app.rag.pipeline import ChatInput, get_pipeline


class NivBotService:
    @staticmethod
    async def chat(
        question: str,
        locality_name: str = "",
        mode: str = "locality",
        compare_names: Optional[Sequence[str]] = None,
    ) -> str:
        out = await run_in_threadpool(
            get_pipeline().run,
            ChatInput(
                question=question,
                locality_name=locality_name,
                mode=mode,
                compare_names=list(compare_names or []),
            ),
        )
        return out.answer
