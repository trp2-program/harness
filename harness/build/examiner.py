"""Has models that did not build the product turn its rules into checks, and settle disputed ones (D9)."""

import ast
import asyncio
import json
import logging
import re

from pydantic import ValidationError

from harness.build.builder import mold_as_text
from harness.build.samples import schedule_kinds
from harness.build.services import as_text, starting_situation
from harness.discovery.mold import Mold, from_json
from harness.models import patient
from harness.verify.checks import Call, Change, Check, CheckSet, kind_of, situation_for
from runtime.helpers import find
from runtime.reader import INTENTS, reading_schema

log = logging.getLogger("harness.examiner")
RULES_PER_CALL = 3


def _obj(**properties) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


STR = {"type": "string"}
CALLS = {"type": "array", "items": _obj(tool=STR, args_json=STR)}
CHECKS_SCHEMA = _obj(
    checks={
        "type": "array",
        "items": _obj(
            rule_ids={"type": "array", "items": STR},
            title=STR,
            changes={"type": "array", "items": _obj(path=STR, value_json=STR)},
            working=STR,
            first=CALLS,
            after_approval=CALLS,
            never={"type": "array", "items": STR},
        ),
    }
)
VERDICT_SCHEMA = _obj(working=STR, first=CALLS, after_approval=CALLS)

CALLS_GUIDE = """Expected calls: list only calls that move money, ask for approval, send goods or set the final \
status, with the arguments that matter as a JSON object in args_json, for example {"amount": 9200, "line_id": "L1"}. \
Leave out replies, notes, reasons and labels. Include approval channels specified by policy. Amounts are whole cents, rounded half up; write the \
arithmetic in working first. If a rule needs approval, first holds the approval request alone and after_approval \
holds any further approval requests in order, then the money and the final status; otherwise after_approval is empty. If something is only offered and the \
customer still has to accept, expect no money call, only the status that waits for them. Every case ends in a final \
status, or in an approval request that waits for one, so first is never empty."""
EXAMINER = f"""You are an examiner. From a client's rules you write checks for software you have never seen. Each \
check is one case: what differs from the starting situation, and the service calls the rules require then. For every \
rule you are given write 1 to 3 checks, choosing cases where a careless programmer goes wrong: the last day inside a \
window and the first day outside it, exactly at a limit and one cent above, a fee, a rounding, an exception that \
beats another rule. Change as little as possible, and keep facts consistent: when you change what a line cost, \
change paid, remaining and list_price together. changes must hold every fact your title \
speaks of that differs from the starting situation. Each change is a path into the starting situation, such as \
reads.payments_get_order.order.delivered_on or reading.claims.defective, and the new value as JSON. To make a service \
refuse, use the path refuse.<tool> with a code such as "out_of_stock". The software sees the customer's words only \
through the reading, so a case about what the customer says sets reading.claims or reading.intent too, or \
reading.details when THE READING ALSO HOLDS lists them. A case about something the customer bought names it in \
reading.items, as an order line calls it. The software knows only what the reading and the services' answers hold: a \
case that turns on a fact, such as what an item contains, puts that fact in an answer that has a place for it. \
A case about scheduled work (an EVENT that is not a customer message) changes event to \
{{"kind": "<that kind>", "payload": {{}}}} and reading to null. All the rules apply to every case, not only \
the rule you are testing, so work out each case against the full list.
{CALLS_GUIDE}
never: tools that must not be called in this case. Name every write tool that changes an order, account or \
subscription and that the rules forbid here, such as a cancel when the customer asked only to pause."""
REFEREE = f"""You settle what a client's rules require in one case. You are given all the rules and the facts. \
Work through the rules one by one, then give the service calls they require.
{CALLS_GUIDE}"""


def missing_refunds(mold: Mold, checks: CheckSet) -> list[str]:
    """A refund policy needs a positive example, even if every rule ID was cited."""
    refunds = {t["name"] for t in checks.tools if kind_of(t) == "money" and "refund" in t["name"]}
    if not refunds:
        return []
    for case in checks.checks:
        for call in case.first + case.after_approval:
            amount = call.args.get("amount")
            if call.tool in refunds and type(amount) is int and amount > 0 and not case.open:
                return []
    return sorted(
        {
            m["rule_id"]
            for m in mold.money
            if "refund" in str(m.get("outcome", "")).lower() and m.get("kind") != "window"
        }
        | {
            r.id
            for r in mold.rules
            if re.search(r"\b(?:are refunded|refund the|refunds? for|refund to)\b", r.text, re.I)
        }
    )


async def write_checks(
    models,
    mold: Mold,
    tools: list[dict],
    role: str = "examine",
    sleep=asyncio.sleep,
    situation: dict | None = None,
) -> CheckSet:
    """At least one valid check for every rule that can be checked by its calls."""
    checks = CheckSet(situation=situation or starting_situation(tools), tools=tools, checks=[])
    wanted = [r.id for r in mold.rules]
    batches = [wanted[start : start + RULES_PER_CALL] for start in range(0, len(wanted), RULES_PER_CALL)]
    answers = await asyncio.gather(*(_ask_for(models, mold, checks, b, role, sleep) for b in batches))
    problems = []
    for batch, raw in zip(batches, answers, strict=True):
        problems += _add(mold, checks, batch, raw)
    # a model that made facts up is told which exist; the last try goes to the paid model
    for retry_role in (role, "examine_last"):
        missed = [r for r in wanted if not any(r in c.rule_ids for c in checks.checks)]
        financial = missing_refunds(mold, checks)
        if financial:
            missed = list(dict.fromkeys(financial + missed))
            problems.append(
                "Include an eligible refund with a positive integer amount in cents, after approval if required. Set reading.intent to refund and set the complaint in reading.claims."
            )
        elif not missed or (retry_role == "examine_last" and 2 * len(missed) <= len(wanted)):
            break
        raw = await _ask_for(models, mold, checks, missed, retry_role, sleep, problems)
        problems = _add(mold, checks, missed, raw)
    if not checks.checks:
        raise RuntimeError("the examiner wrote no usable checks; nothing may be released unchecked")
    if missing_refunds(mold, checks):
        raise RuntimeError("no positive refund case for the refund policy; cannot verify payments")
    return checks


async def _ask_for(
    models, mold: Mold, checks: CheckSet, rule_ids: list[str], role: str, sleep, problems=()
) -> list[dict]:
    again = ""
    if problems:
        again = (
            "\n\nYour earlier checks could not be used:\n- "
            + "\n- ".join(dict.fromkeys(problems))
            + "\nThe only facts a change may set are: "
            + ", ".join(_fact_paths(checks.situation))
            + ", and refuse.<tool>."
        )
    messages = [
        {"role": "system", "content": EXAMINER},
        {
            "role": "user",
            "content": f"{mold_as_text(mold)}\n\nSERVICES:\n{as_text(checks.tools, schedule_kinds(mold))}\n\nSTARTING SITUATION:\n"
            f"{_compact(checks.situation)}\n\n{_intents(mold)}\n\nWrite checks for: {', '.join(rule_ids)}{again}",
        },
    ]
    try:
        return (await ask(models, role, messages, CHECKS_SCHEMA, sleep)).get("checks", [])
    except Exception as e:  # noqa: BLE001 - the rules left without checks are asked again
        log.warning("no checks for %s: %s", rule_ids, e)
        return []


def _intents(mold: Mold) -> str:
    own = [i["name"] for i in (mold.reading or {}).get("intents", [])]
    return (
        f"reading.intent is one of {', '.join([*INTENTS[:-1], *own, 'other'])}. A customer who reports a problem with "
        "something they bought has the intent refund, whatever the starting situation's intent is. "
        "Set the matching boolean in reading.claims, including spoiled and has_photo if listed. "
        "Do not invent details or put evidence flags inside reading.details."
    )


def _path(path: str, situation: dict) -> str:
    """A fact path in the bench's dotted form: lines[0] becomes lines.0, a bare read gets its reads. prefix."""
    path = re.sub(r"\[(\d+)\]", r".\1", path.strip()).strip(".")
    if path == "event.virtual_now":
        return "virtual_now"
    path = re.sub(r"""\.get\(["'](\w+)["']\)""", r".\1", path)
    reading = situation.get("reading") or {}
    inner = re.fullmatch(r"reading\.(?:details|claims)\.(\w+)(.*)", path)
    if inner and inner[1] in reading:
        path = f"reading.{inner[1]}{inner[2]}"
    reads = situation.get("reads", {})
    first, _, rest = path.partition(".")
    if first in ("read", "reading") and rest.split(".")[0] in reads:
        path = rest
    if path.split(".")[0] in reads:
        path = f"reads.{path}"
    return path


def _value(text):
    """A changed value as the model wrote it: JSON, JSON with trailing words, a Python literal, or bare text."""
    if text is not None and not isinstance(text, str):
        return text
    text = (text or "").strip()
    try:
        return json.loads(text)
    except ValueError:
        pass
    try:
        value, end = json.JSONDecoder().raw_decode(text)
        # a bare 2026-03-10T18:00 would be cut to 2026, so only brackets may follow a plain value
        if text[0] in '{["' or not text[end:].strip(" \n}],"):
            return value
    except ValueError:
        pass
    if text[:1] in ("}", "]", ","):
        raise ValueError(f"not a value: {text[:40]}")
    words = {"None": None, "True": True, "False": False, "": None}
    return words.get(text, text.strip("'\""))


def _change(path: str, value) -> Change:
    """The items a customer names are a list, though a model may write them as one text."""
    if path == "reading.items" and not isinstance(value, list):
        value = [x for x in re.split(r"\s*[,;]\s*", str(value or "")) if x]
    return Change(path=path, value=value)


def _fact_paths(value, prefix: str = "") -> list[str]:
    if isinstance(value, dict) and value:
        items = value.items()
    elif isinstance(value, list) and value:
        items = enumerate(value)
    else:
        return [prefix]
    return [p for key, v in items for p in _fact_paths(v, f"{prefix}.{key}" if prefix else str(key))]


def _add(mold: Mold, checks: CheckSet, rule_ids: list[str], answer: list[dict]) -> list[str]:
    """Keep the usable checks; returns why the others were dropped."""
    problems = []
    for raw in answer:
        try:
            check = Check(
                id=f"C{len(checks.checks) + 1}",
                rule_ids=[r for r in raw["rule_ids"] if any(r == m.id for m in mold.rules)] or rule_ids[:1],
                title=raw["title"],
                changes=[
                    _change(_path(c["path"], checks.situation), _value(c["value_json"]))
                    for c in raw["changes"]
                ],
                first=_calls(raw["first"]),
                after_approval=_calls(raw["after_approval"]),
                never=raw["never"],
            )
            check.changes += _item_named(check, checks.situation)
            problem = wrong_with(check, checks) or reading_problem(mold, checks, check)
        except (ValueError, KeyError, TypeError, IndexError, ValidationError) as e:
            problem = f"{type(e).__name__}: {e}"
        if problem:
            log.warning("a check was dropped: %s", problem)
            problems.append(problem)
            continue
        checks.checks.append(check)
    return problems


def reading_problem(mold: Mold, checks: CheckSet, check: Check) -> str | None:
    """Validate the whole object too: a change can replace a parent with invented children."""
    reading = situation_for(checks.situation, check.changes).get("reading")
    if reading is None:
        return None
    props = reading_schema(mold.reading)["properties"]
    if not isinstance(reading, dict) or reading.get("intent") not in props["intent"]["enum"]:
        return "unknown reading.intent; use a registered intent"
    for part in ("claims", "details"):
        if not isinstance(reading.get(part, {}), dict):
            return f"reading.{part} must be an object"
        allowed = props.get(part, {}).get("properties", {})
        for name, value in (reading.get(part) or {}).items():
            if name not in allowed:
                return f"unknown reading.{part}.{name}; the live reader drops this field"
            if part == "claims" and not isinstance(value, bool):
                return f"reading.claims.{name} must be boolean"
            if part == "details" and value is not None and not isinstance(value, str):
                return f"reading.details.{name} must be text or null"
    return None


def _item_named(check: Check, base: dict) -> list[Change]:
    """The item of a reported problem, when the case leaves it out: asking which one would be the right answer."""
    if any(c.path.startswith("reading.items") for c in check.changes):
        return []
    try:
        case = situation_for(base, check.changes)
    except (KeyError, TypeError, IndexError, ValueError):
        return []
    reading = case.get("reading")
    if not isinstance(reading, dict) or reading.get("items") or "items" not in reading:
        return []
    if not any(c.path.startswith("reading.claims.") and c.value is True for c in check.changes):
        return []
    lines = [line for line in find("lines", *case.get("reads", {}).values()) or [] if isinstance(line, dict)]
    names = [n for line in lines if (n := line.get("item") or line.get("title") or line.get("name"))]
    told = json.dumps([c.value for c in check.changes if c.path.endswith("text")]).lower()
    said = [n for n in names if str(n).lower() in told] or names
    return [Change(path="reading.items", value=said[:1])] if said else []


def wrong_with(check: Check, checks: CheckSet) -> str | None:
    """Why a check cannot be used: it names a fact, tool or argument that does not exist."""
    tools = {t["name"]: t["inputSchema"].get("properties", {}) for t in checks.tools}
    for change in check.changes:
        if not change.path.startswith("refuse.") and not _exists(checks.situation, change.path):
            return f"no such fact: {change.path}"
    for call in [*check.first, *check.after_approval]:
        if call.tool in check.never:
            return f"{call.tool} is both required and forbidden"
        if call.tool not in tools:
            return f"no such tool: {call.tool}"
        if unknown := [a for a in call.args if a not in tools[call.tool]]:
            return f"{call.tool} has no {unknown}"
    if not check.first:
        return f"{check.title}: first is empty, but every case ends in a status or an approval request"
    if not check.changes:
        return f"{check.title}: changes is empty, so this is only the ordinary case"
    if all(c.path.endswith(".text") for c in check.changes) and not any(
        c.path.startswith("reading") for c in check.changes
    ):
        return (
            f"{check.title}: only the message's words change, but the software sees them only through the "
            "reading; set the reading fields that the words imply"
        )
    situation_for(checks.situation, check.changes)
    return None


def _exists(situation: dict, path: str) -> bool:
    spot = situation
    for name in path.split("."):
        if isinstance(spot, list) and name.isdigit() and int(name) < len(spot):
            spot = spot[int(name)]
        elif isinstance(spot, dict) and name in spot:
            spot = spot[name]
        else:
            return False
    return True


async def second_opinion(models, mold: Mold, checks: CheckSet, check: Check, sleep=asyncio.sleep) -> Check:
    """The calls another model expects in the same case, without being told anyone's answer."""
    situation = situation_for(checks.situation, check.changes)
    messages = [
        {"role": "system", "content": REFEREE},
        {
            "role": "user",
            "content": f"{mold_as_text(mold)}\n\nSERVICES:\n{as_text(checks.tools, schedule_kinds(mold))}\n\nCASE:\n{_compact(situation)}",
        },
    ]
    raw = await ask(models, "referee", messages, VERDICT_SCHEMA, sleep)
    return check.model_copy(
        update={"first": _calls(raw["first"]), "after_approval": _calls(raw["after_approval"])}
    )


def _calls(raw: list[dict]) -> list[Call]:
    calls = []
    for c in raw:
        args = _args(c.get("args_json") or "{}")
        calls.append(Call(tool=c["tool"], args=args if isinstance(args, dict) else {}))
    return calls


def _args(text):
    """A call's arguments; some models leave out the opening bracket, or write order_id="H-1", amount=900."""
    try:
        return from_json(text)
    except ValueError:
        pass
    for start in ('{"', "{"):
        try:
            return json.JSONDecoder().raw_decode(start + text.lstrip(' "{'))[0]
        except ValueError:
            pass
    try:
        call = ast.parse(f"f({text.strip()})", mode="eval").body
        if not call.args:
            return {k.arg: ast.literal_eval(k.value) for k in call.keywords if k.arg}
    except (SyntaxError, ValueError, AttributeError):
        pass
    raise ValueError(f"not a call's arguments: {text[:80]}")


def _compact(value) -> str:
    return json.dumps(value, separators=(",", ":"))


async def ask(models, role: str, messages: list[dict], schema: dict, sleep) -> dict:
    last: Exception | None = None
    for _ in range(3):
        try:
            out = await patient.complete(models, role, messages, schema, max_tokens=12000, sleep=sleep)
            return json.loads(out.text)
        except ValueError as e:
            last = e
    raise RuntimeError(f"no usable answer for {role}: {last}")


def scored(checks: CheckSet) -> set[str]:
    return {t["name"] for t in checks.tools if kind_of(t) in ("money", "approval", "status", "other")}
