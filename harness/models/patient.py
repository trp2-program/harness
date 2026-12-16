"""Waits out moments when every model of a role is busy; stages that build can afford to."""

import asyncio
import logging

from harness.models.pool import NoCapacity

log = logging.getLogger("harness.models")


async def complete(
    models, role: str, messages, schema=None, max_tokens=1024, tries=10, wait_s=30, sleep=asyncio.sleep
):
    for attempt in range(1, tries + 1):
        try:
            return await models.complete(role, messages, schema, max_tokens=max_tokens)
        except NoCapacity:
            if attempt == tries:
                raise
            log.info("every model for %s is busy; waiting %d s (try %d of %d)", role, wait_s, attempt, tries)
            await sleep(wait_s)
