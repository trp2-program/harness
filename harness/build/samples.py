"""What an unseen client's services answer, and one ordinary case built on it (E7).

The service notes describe Halden's tools by hand; for any other tool the practice copy is asked, read-only, and a
model writes what cannot be reached. A client with such tools gets its own starting situation, so the checks and the
builders see that client's data, not Halden's.
"""

import asyncio
import json
import logging
from pathlib import Path

from harness.build.services import NOTES, read_example, starting_situation
from harness.discovery.mold import STR, Mold, _ask, _list, _obj, from_json, scheduled_in
from harness.verify.checks import kind_of
from runtime.contract import Reading
from runtime.helpers import find, moment, week_of

log = logging.getLogger("harness.samples")
QUERY_ARGS = ("query", "q", "search")
# a search answers in its real shape even when it finds nobody
WHOSE_ARGS = (*QUERY_ARGS, "customer", "customer_id", "email")


def blank_reading(mold: Mold) -> dict:
    """Every field the reading holds for this client, unset."""
    reading = Reading().model_dump()
    extra = mold.reading or {}
    reading["claims"] |= {c["name"]: False for c in extra.get("claims", [])}
    reading["details"] = {d["name"]: None for d in extra.get("details", [])}
    if not reading["details"]:
        del reading["details"]
    return reading


def within_reading(reading: dict, mold: Mold) -> dict:
    """Only the claims and details this client's reading holds, as the reader would give them (D19)."""
    blank = blank_reading(mold)
    kept = {k: v for k, v in reading.items() if k not in ("claims", "details")}
    kept["claims"] = {k: v for k, v in reading.get("claims", {}).items() if k in blank["claims"]}
    if "details" in blank:
        given = {k: v for k, v in (reading.get("details") or {}).items() if k in blank["details"]}
        kept["details"] = {**blank["details"], **given}
    return kept


def unknown_reads(tools: list[dict]) -> list[dict]:
    return [t for t in tools if kind_of(t) == "read" and t["name"] not in NOTES["reads"]]


async def probe(world, tools: list[dict], today: str, rounds: int = 3) -> dict[str, object]:
    """Real answers from the practice copy, each call's arguments taken from earlier answers or today's date."""
    pool: dict[str, set[str]] = {}
    found: dict[str, object] = {}
    waiting = unknown_reads(tools)
    for _ in range(rounds):
        progress = False
        for tool in waiting:
            if tool["name"] in found or (args := _fill(tool, pool, today)) is None:
                continue
            try:
                answer = await world.call(tool["name"], **args)
            except Exception as e:  # noqa: BLE001 - a refused probe only means no sample
                log.info("probe %s(%s) refused: %s", tool["name"], args, e)
                continue
            found[tool["name"]] = answer
            _harvest(answer, pool)
            progress = True
        if not progress:
            break
    for tool in waiting:
        needed = tool.get("inputSchema", {}).get("required", [])
        if tool["name"] not in found and needed and all(a in WHOSE_ARGS for a in needed):
            try:
                found[tool["name"]] = await world.call(tool["name"], **dict.fromkeys(needed, "nobody"))
            except Exception as e:  # noqa: BLE001 - a refused probe only means no sample
                log.info("probe %s refused: %s", tool["name"], e)
    log.info("probed %s of %s unknown read tools: %s", len(found), len(waiting), sorted(found))
    return found


def learned(logs: Path, tools: list[dict]) -> dict[str, object]:
    """The fullest answer running products have logged for each unknown read tool that is described the same."""
    wanted = {(t["name"], t.get("description", "")) for t in unknown_reads(tools)}
    best: dict[str, str] = {}
    for path in sorted(logs.glob("*/*.log")):
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.startswith('{"shape_of"'):
                continue
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            tool, answer = entry["shape_of"], json.dumps(entry["answer"])
            if (tool, entry["described"]) in wanted and len(answer) > len(best.get(tool, "")):
                best[tool] = answer
    return {tool: json.loads(answer) for tool, answer in best.items()}


def known_answers(probed: dict, logged: dict) -> dict:
    """What a service really answered, formats included; a logged outline only where that was empty or missing."""
    return {**logged, **{t: a for t, a in probed.items() if t not in logged or _says_something(a)}}


def _says_something(answer) -> bool:
    return any(answer.values()) if isinstance(answer, dict) else bool(answer)


def _fill(tool: dict, pool: dict[str, set[str]], today: str) -> dict | None:
    args = {}
    for name in tool.get("inputSchema", {}).get("required", []):
        if pool.get(name):
            args[name] = sorted(pool[name])[0]
        elif "date" in name:
            args[name] = today[:10]
        elif name in QUERY_ARGS and (pool.get("email") or pool.get("customer")):
            args[name] = sorted(pool.get("email") or pool["customer"])[0]
        else:
            return None
    return args


def _harvest(value, pool: dict[str, set[str]], parent: str = "") -> None:
    if isinstance(value, dict):
        for key, v in value.items():
            if isinstance(v, str) and v:
                pool.setdefault(key, set()).add(v)
                if key == "id" and parent:
                    pool.setdefault(_id_name(parent), set()).add(v)
            _harvest(v, pool, key)
    elif isinstance(value, list):
        for item in value:
            if isinstance(item, str) and item and parent:
                pool.setdefault(_id_name(parent), set()).add(item)
            else:
                _harvest(item, pool, parent)


def _id_name(parent: str) -> str:
    """accounts -> account_id, order_ids -> order_id, page -> page_id."""
    if parent.endswith("_ids"):
        return parent[:-1]
    if parent.endswith("_id"):
        return parent
    return parent.removesuffix("s") + "_id"


EXAMPLE_TRIES = 4
EXAMPLES_SCHEMA = _obj(examples=_list(_obj(tool=STR, answer_json=STR)))
EXAMPLES_PROMPT = (
    "You describe a client's software services. For each tool listed, write the JSON it would answer to one ordinary "
    "call, from its name, description and arguments, the client's spec, and the real answers shown. Use the field "
    "names and nesting the real answers use for the same things. Amounts are whole cents. Give each answer as a "
    "JSON string."
)


async def written_examples(models, mold: Mold, tools: list[dict], found: dict, sleep=asyncio.sleep) -> dict:
    """A model's answer for each unknown read tool the probe could not reach."""
    wanted = [t for t in unknown_reads(tools) if t["name"] not in found]
    if not wanted:
        return {}
    from harness.build.builder import mold_as_text

    listed = "\n".join(
        f"{t['name']}({json.dumps(t.get('inputSchema', {}).get('properties', {}))}): {t.get('description', '')}"
        for t in wanted
    )
    real = "\n".join(f"{name} -> {json.dumps(answer)}" for name, answer in found.items()) or "(none)"
    messages = [
        {"role": "system", "content": EXAMPLES_PROMPT},
        {"role": "user", "content": f"{mold_as_text(mold)}\n\nREAL ANSWERS:\n{real}\n\nTOOLS:\n{listed}"},
    ]
    written: dict = {}
    names = {t["name"] for t in wanted}
    for _ in range(EXAMPLE_TRIES):
        missing = ", ".join(sorted(names - set(written)))
        ask = [*messages, {"role": "user", "content": f"Write one example for each of: {missing}"}]
        try:
            raw = await _ask(models, ask, EXAMPLES_SCHEMA, 3000, sleep)
        except Exception as e:  # noqa: BLE001 - asked again below
            log.warning("no written examples: %s", e)
            continue
        for entry in raw.get("examples", []):
            try:
                answer = from_json(entry["answer_json"])
            except (ValueError, KeyError, TypeError):
                continue
            if entry.get("tool") in names and isinstance(answer, dict) and answer:
                written[entry["tool"]] = answer
        if names <= set(written):
            return written
    # builds that read nothing all fail the same way, so the order stops here and is taken up again
    raise RuntimeError(f"no example answer for {', '.join(sorted(names - set(written)))}")


def with_examples(tools: list[dict], examples: dict) -> list[dict]:
    return [{**t, "example": examples[t["name"]]} if t["name"] in examples else t for t in tools]


def guessed(tools: list[dict], written: dict) -> list[dict]:
    """Examples a model wrote, marked so that a builder does not rely on their nesting."""
    return [{**t, "guessed": True} if t["name"] in written else t for t in with_examples(tools, written)]


SITUATION_SCHEMA = _obj(
    event_payload_json=STR, reading_json=STR, reads=_list(_obj(tool=STR, answer_json=STR))
)
SITUATION_PROMPT = (
    "You set up the starting case for testing a client's software. Write one ordinary case: one known customer of "
    "this client sends the most common request the rules cover, with nothing unusual about it. Give the payload of "
    "the delivery that starts it, the reading of the customer's words, and what each read tool answers in this case. "
    "Keep every answer exactly in the shape of that tool's example: the same keys and nesting, only the values "
    "changed, so that every answer describes the same customer, account, order and dates. The customer's own words "
    "go where the example keeps them. It is now {today}: what already happened, such as a delivery, is dated in the days just "
    "before, and what the customer asks for is still to come and in time for every rule and cutoff, so that the "
    "request can be carried out at once. Give every detail the request needs. Amounts are whole cents. Give each "
    "piece as a JSON string."
)


def _take(base: dict, reads: dict, written: dict) -> list[str]:
    """Puts each written answer with the example's keys in the case; returns the tools still without one."""
    left = []
    for name, example in reads.items():
        answer = written.get(name)
        if isinstance(answer, dict) and isinstance(example, dict) and set(example) <= set(answer):
            base["reads"][name] = {k: answer[k] for k in example}
        else:
            left.append(name)
    return left


def _add_up(answer) -> None:
    """What remains of a payment follows from the rest; a model writes it wrong often enough to spoil a case."""
    parts = [answer.get(k) for k in ("paid", "refunded", "credited")] if isinstance(answer, dict) else [None]
    if "remaining" in (answer or {}) and all(isinstance(p, int) for p in parts):
        answer["remaining"] = max(parts[0] - parts[1] - parts[2], 0)


def said_in_full(today: str) -> str:
    """A moment with its weekday and ISO week, which a model gets wrong when it works them out."""
    when = moment(today)
    return f"{when:%A %Y-%m-%d %H:%M} UTC, in week {week_of(when)}"


async def client_situation(
    models, mold: Mold, tools: list[dict], today: str, sleep=asyncio.sleep
) -> dict | None:
    """One ordinary case in this client's own data, or None to keep the notes' starting situation."""
    if not unknown_reads(tools):
        return None
    from harness.build.builder import mold_as_text

    base = starting_situation(tools)
    reads = {t["name"]: read_example(t) for t in tools if kind_of(t) == "read"}
    shown = "\n".join(f"{name} -> {json.dumps(example)}" for name, example in reads.items())
    ask = (
        f"{mold_as_text(mold)}\n\nDELIVERY: {base['event']['kind']}, payload like {json.dumps(base['event']['payload'])}"
        f"\n\nREADING fields: {json.dumps(blank_reading(mold))}\n\nREAD TOOLS AND THEIR EXAMPLES:\n{shown}"
    )
    messages = [
        {"role": "system", "content": SITUATION_PROMPT.format(today=said_in_full(today))},
        {"role": "user", "content": ask},
    ]
    try:
        raw = await _ask(models, messages, SITUATION_SCHEMA, 4000, sleep)
        payload = from_json(raw["event_payload_json"])
        reading = within_reading(Reading.model_validate(from_json(raw["reading_json"])).model_dump(), mold)
        written = {e["tool"]: from_json(e["answer_json"]) for e in raw["reads"]}
    except Exception as e:  # noqa: BLE001 - the notes' situation is still a usable start
        log.warning("no starting situation for this client: %s", e)
        return None
    left = _take(base, reads, written)
    if left:
        # a left-out answer keeps placeholders, such as a payment of 1 cent, that no case can be judged on
        told = {"reading": reading, "answers": {n: base["reads"][n] for n in reads if n not in left}}
        wanted = "\n".join(f"{n} -> {json.dumps(reads[n])}" for n in left)
        more = [
            *messages,
            {
                "role": "user",
                "content": f"The case so far:\n{json.dumps(told)}\n\nOnly these answers are still "
                f"missing. Write reads for them, each with exactly these keys, in the same case:\n{wanted}",
            },
        ]
        try:
            raw = await _ask(models, more, SITUATION_SCHEMA, 3000, sleep)
            written = {e["tool"]: from_json(e["answer_json"]) for e in raw["reads"]}
        except Exception as e:  # noqa: BLE001 - the examples still stand
            log.warning("the starting situation stays incomplete: %s", e)
            written = {}
        left = _take(base, {n: reads[n] for n in left}, written)
    for name in left:
        log.info("starting situation keeps the example for %s", name)
    if isinstance(payload, dict) and payload:
        base["event"]["payload"] = payload
    for answer in base["reads"].values():
        _add_up(answer)
    base["reading"] = reading
    base["virtual_now"] = today
    return base


def schedule_kinds(mold: Mold | None) -> list[str]:
    """The scheduled deliveries the interview or the spec names, such as schedule.renewals."""
    return scheduled_in(json.dumps(mold.model_dump())) if mold else []


def schedule_cases(mold: Mold | None) -> list:
    """One case per scheduled delivery the spec names: no customer, no reading."""
    from harness.verify.checks import Change, Check

    return [
        Check(id=f"S{n}", rule_ids=[], title=f"the {kind} delivery", first=[], after_approval=[],
              changes=[Change(path="event", value={"kind": kind, "payload": {}}), Change(path="reading", value=None)])
        for n, kind in enumerate(schedule_kinds(mold), 1)
    ]  # fmt: skip


SAID = {"week": "next week", "until": "three weeks", "address": "22 Oak Lane, Dublin 2"}


def wish_cases(mold: Mold | None, situation: dict) -> list:
    """One case per request of this client's own, in a customer's words and naming what they have now (D54)."""
    from harness.verify.checks import Change, Check

    reading = situation.get("reading") or {}
    lines = [x for x in find("lines", *situation.get("reads", {}).values()) or [] if isinstance(x, dict)]
    has = [n for line in lines if (n := line.get("item") or line.get("title") or line.get("name"))]
    found = []
    for n, intent in enumerate((mold.reading or {}).get("intents", []) if mold else [], 1):
        changes = {"reading.intent": intent["name"], "reading.items": has[:1]}
        for name in reading.get("details") or {}:
            said = next((v for k, v in reversed(SAID.items()) if k in name), None)
            changes[f"reading.details.{name}"] = said or (has[-1] if has else None)
        found.append(
            Check(id=f"I{n}", rule_ids=[], title=f"in the customer's words: {intent['when']}", first=[],
                  after_approval=[], changes=[Change(path=p, value=v) for p, v in changes.items()])
        )  # fmt: skip
    return found


def line_cases(situation: dict) -> list:
    """What a customer may mean by the items they report, when this client's orders have lines with a quantity (D54)."""
    from harness.verify.checks import Change, Check

    at = next((path for path, value in _lists(situation.get("reads", {})) if path.endswith(".lines")), None)
    reading = situation.get("reading")
    line = find("lines", *situation.get("reads", {}).values()) if at and reading else None
    if not line or not isinstance(line[0], dict) or not {"item", "price", "qty"} <= set(line[0]):
        return []
    three = {**line[0], "price": "10.00" if isinstance(line[0]["price"], str) else 1000, "qty": 3}
    same = {f"reads.{at}": [three], "reading.intent": "refund", "reading.claims.missing_parts": True}
    same |= {f"reading.details.{name}": None for name in reading.get("details") or {}}
    same[f"reads.{at.removesuffix('.lines')}.total"] = 3000
    for tool, answer in situation["reads"].items():
        if isinstance(answer, dict) and {"paid", "remaining"} <= set(answer):
            same |= {f"reads.{tool}.{k}": 3000 if k in ("paid", "remaining") else 0
                     for k in ("paid", "remaining", "refunded", "credited") if k in answer}  # fmt: skip
    said = {
        "one of three of the same item is missing": [f"1 x {three['item']}"],
        "something is missing and the customer does not name it": [],
        "everything in the order is missing": ["the whole box"],
    }
    return [
        Check(id=f"L{n}", rule_ids=[], title=title, first=[], after_approval=[],
              changes=[Change(path=p, value=v) for p, v in {**same, "reading.items": items}.items()])
        for n, (title, items) in enumerate(said.items(), 1)
    ]  # fmt: skip


def _lists(value, path: str = ""):
    if isinstance(value, list):
        yield path, value
    elif isinstance(value, dict):
        for key, inner in value.items():
            yield from _lists(inner, f"{path}.{key}" if path else key)
