"""Source-bound offline evaluation of one saved CAF activity."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import Field, StrictBool, StrictFloat

from .caf_activity_evaluation import Activity
from .models import StrictModel

Ref = Annotated[str, Field(min_length=1, max_length=512)]
Hash = Annotated[str, Field(pattern="^[a-f0-9]{64}$")]


class Value(StrictModel):
    value: StrictBool | StrictFloat
    reliable: StrictBool


class PassRequest(StrictModel):
    source_sha256: Hash
    diagram: Ref
    inputs: dict[Ref, Value] = Field(max_length=256)
    memory: dict[Ref, Value] = Field(max_length=256)


def activity_evaluation_router(get_caf):
    router = APIRouter(prefix="/api/caf/{id}/activity-pass")

    @router.get("")
    def profile(id: str, diagram: Annotated[str, Query(min_length=1, max_length=512)]):
        return Activity(get_caf(id), diagram).profile()

    @router.post("")
    async def evaluate(id: str, body: PassRequest):
        archive = get_caf(id)
        if archive.hash != body.source_sha256:
            raise ValueError("The selected CAF changed. Reopen the activity input list.")
        data = body.model_dump()

        def run():
            return Activity(archive, body.diagram).evaluate(data["inputs"], data["memory"])

        return await asyncio.to_thread(run)

    return router
