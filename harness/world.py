import asyncio
import logging

from runtime.world import WorldClient, WorldError, transient, wait_for

__all__ = ["PatientWorld", "WorldClient", "WorldError"]
log = logging.getLogger("harness.world")

WAITS = (2, 4, 8, 16, 30)
# the run is lost if these never arrive, so they are tried for about ten minutes
REPORTS = ("mark_build_complete", "report_change_live")
REPORT_WAITS = (*WAITS, *(30,) * 14)


class PatientWorld(WorldClient):
    """The factory's client: a call that fails for a moment is tried again with growing waits."""

    def __init__(self, *args, sleep=asyncio.sleep, **kwargs):
        super().__init__(*args, **kwargs)
        self._sleep = sleep

    async def call(self, tool: str, **arguments) -> dict:
        waits = REPORT_WAITS if tool in REPORTS else WAITS
        return await self._patiently(tool, waits, lambda: super(PatientWorld, self).call(tool, **arguments))

    async def list_tools(self) -> list[dict]:
        return await self._patiently("tools/list", WAITS, super().list_tools)

    async def _patiently(self, name: str, waits, attempt):
        failed = False
        for delay in (*waits, None):
            try:
                return await attempt()
            except (WorldError, OSError) as e:
                if failed and name in REPORTS and "phase_closed" in str(e):
                    log.info("%s had arrived; only its answer was lost", name)
                    return {}
                if delay is None or not transient(e):
                    raise
                failed = True
                log.warning("%s failed, trying again in about %s s: %s", name, delay, str(e)[:160])
                await self._sleep(wait_for(delay, e))
