from __future__ import annotations

import asyncio
from typing import Any, Awaitable, Callable, Iterable, List, TypeVar

T = TypeVar("T")
R = TypeVar("R")

async def run_with_concurrency(
    items: Iterable[T],
    limit: int,
    worker: Callable[[T], Awaitable[R]],
) -> List[R]:
    sem = asyncio.Semaphore(max(1, int(limit or 1)))
    results: List[R] = []

    async def _one(item: T) -> None:
        async with sem:
            results.append(await worker(item))

    await asyncio.gather(*[_one(i) for i in items])
    return results
