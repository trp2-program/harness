"""What the reading of a customer message must hold for this client, beyond the fixed list (D19)."""

import asyncio
import logging

from harness.discovery.mold import STR, Mold, _ask, _list, _obj
from harness.verify.checks import kind_of
from runtime.contract import Claims
from runtime.reader import INTENTS

log = logging.getLogger("harness.discovery")
NOT_THE_CUSTOMERS = {
    "idempotency_key",
    "amount",
    "reason",
    "text",
    "status",
    "channel",
    "subject",
    "summary",
    "customer",
    "email",
}
PROMPT = (
    "A model reads each customer message for a client's software and reports facts the software decides on; it "
    "never decides. It already reports these intents: "
    + ", ".join(INTENTS)
    + "; and these claims: "
    + ", ".join(Claims.model_fields)
    + ". From the client's rules and the services' write tools, list only what is "
    "missing. intents: each other kind of customer request that the rules or a write tool treat differently, such "
    "as cancelling or changing something, as a short snake_case name and when it applies. claims: each other fact "
    "a customer states that a rule turns on, true or false, such as a symptom or a circumstance. Never a fact the "
    "software looks up or works out: whether a request is in time, an amount or a limit, what kind of customer or "
    "order it is, what an account lists. details: which of "
    "the listed arguments only the customer can give, such as a date, choice or address they name, and what it "
    "holds. For a date or a week, say that a length of time, such as for three weeks, counts too. Add nothing "
    "the existing ones already cover: an empty list is the right answer when nothing is missing."
)


def candidates(tools: list[dict]) -> list[str]:
    """Arguments of write tools that a customer's words may supply."""
    names = set()
    for tool in tools:
        if kind_of(tool) in ("read", "text", "status", "approval"):
            continue
        for arg in tool["inputSchema"].get("properties", {}):
            if arg not in NOT_THE_CUSTOMERS and not arg.endswith(("_id", "_ids")):
                names.add(arg)
    return sorted(names)


async def reading_for(models, mold: Mold, tools: list[dict], sleep=asyncio.sleep) -> dict:
    """The intents, claims and details to add; empty when the fixed list covers this client."""
    from harness.build.builder import mold_as_text

    writes = [t for t in tools if kind_of(t) != "read"]
    listed = "\n".join(f"{t['name']}({', '.join(t['inputSchema'].get('properties', {}))}): "
                       f"{t.get('description', '')}" for t in writes)  # fmt: skip
    allowed = candidates(tools)
    entry = _obj(name=STR, when=STR)
    schema = _obj(
        intents=_list(entry),
        claims=_list(entry),
        details=_list(_obj(name={"type": "string", "enum": allowed}, when=STR)) if allowed else _list(entry),
    )
    messages = [
        {"role": "system", "content": PROMPT},
        {
            "role": "user",
            "content": f"{mold_as_text(mold)}\n\nWRITE TOOLS:\n{listed}\n\nARGUMENTS: {', '.join(allowed) or '(none)'}",
        },
    ]
    try:
        raw = await _ask(models, messages, schema, 2000, sleep)
    except Exception as e:  # noqa: BLE001 - the fixed list still reads every message
        log.warning("no client reading vocabulary: %s", e)
        raw = {}
    return with_evidence(mold, tidy(raw, allowed))


def with_evidence(mold: Mold, extra: dict) -> dict:
    """Evidence is a customer claim, even when no write tool takes it as an argument."""
    text = " ".join(r.text.lower() for r in mold.rules)
    claims = list(extra.get("claims", []))
    for word, name, when in (
        ("photo", "has_photo", "the customer supplied a photo, not just a promise to send one"),
        ("spoil", "spoiled", "the customer reports spoiled food"),
    ):
        if word in text and not any(c["name"] == name for c in claims):
            claims.append({"name": name, "when": when})
    return {**extra, "claims": claims} if claims else extra


# words of facts that the clock, an amount or a record settles; a reader can only guess them, mostly as false
LOOKED_UP = set(
    "within after before late cutoff deadline window large over above below limit threshold duplicate repeat "
    "repeated customer account declared listed".split()
)


def tidy(raw: dict, allowed: list[str]) -> dict:
    taken = {*INTENTS, *Claims.model_fields}
    found: dict[str, list[dict]] = {}
    for part, keep in (("intents", None), ("claims", None), ("details", set(allowed))):
        for entry in raw.get(part, []):
            name = "_".join(str(entry.get("name", "")).lower().split()).strip("_")
            if not name.isidentifier() or name in taken or (keep is not None and name not in keep):
                continue
            if part == "claims" and LOOKED_UP & set(name.split("_")):
                log.info("claim %s dropped: the software looks it up", name)
                continue
            taken.add(name)
            found.setdefault(part, []).append({"name": name, "when": str(entry.get("when", ""))[:200]})
    return found
