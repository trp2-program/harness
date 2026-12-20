"""Describes a client's services to the builder and the examiner, and sets up the starting situation."""

import copy
import json
import re
from pathlib import Path

import yaml

from harness.verify.checks import Change, Check, kind_of
from runtime.helpers import find

NOTES = yaml.safe_load(Path(__file__).with_name("service_notes.yaml").read_text(encoding="utf-8"))
NOT_SERVICES = {"view", "ask_person", "practice_reset", "mark_build_complete", "report_change_live"}


def service_tools(listed: list[dict]) -> list[dict]:
    """The client's own services, without the tools only the harness uses."""
    return [
        {"name": t["name"], "description": t.get("description", ""), "inputSchema": t.get("inputSchema", {}),
         "outputSchema": t.get("outputSchema")}
        for t in listed
        if t["name"] not in NOT_SERVICES
    ]  # fmt: skip


def as_text(tools: list[dict], schedules: list[str] | tuple = ()) -> str:
    lines = [NOTES["general"].strip()]
    for kind, payload in NOTES["events"].items():
        lines.append(f'EVENT event["kind"] == "{kind}", event["payload"] like {json.dumps(payload)}')
    for kind in schedules:
        lines.append(
            f'EVENT event["kind"] == "{kind}": scheduled work, not a customer message; there is no ticket and no '
            'reading, the payload may be empty, and event["virtual_now"] gives the day'
        )
    for tool in tools:
        kind, name = kind_of(tool), tool["name"]
        schema = tool["inputSchema"]
        needed = schema.get("required", [])
        args = ", ".join(
            f"{a}: {_type_of(spec)}{'' if a in needed else ' (optional)'}"
            for a, spec in schema.get("properties", {}).items()
            if a != "idempotency_key"
        )
        if kind == "read":
            known = NOTES["reads"].get(name, {})
            note = known.get("note") or _own_words(tool)
            if tool.get("guessed"):
                note = (
                    f"GUESSED: the real answer may sit inside one key, so read it as flat(read(...)). {note}"
                )
            note = f"{note} {_where_from(tool, tools)}"
            lines.append(f"READ {name}({args}) -> {json.dumps(read_example(tool))}  {note}".strip())
        else:
            lines.append(f"WRITE {name}({args})  {_write_note(tool) or _own_words(tool)}".strip())
    return "\n".join(lines)


def _where_from(tool: dict, tools: list[dict]) -> str:
    """The exact call for a read whose id neither an event nor another service's answer gives."""
    if tool["name"] in NOTES["reads"]:
        return ""
    given = {key for payload in NOTES["events"].values() for key in payload}
    others = [read_example(t) for t in tools if kind_of(t) == "read" and t["name"] != tool["name"]]
    for arg in tool["inputSchema"].get("required", []):
        if arg.endswith("_id") and arg not in given and find(arg, *others) is None:
            return (
                f"NO EVENT OR ANSWER GIVES {arg}: in fetch, always read this as found = first_found(read, "
                f'"{tool["name"]}", "{arg}", find("{arg}", ticket, order), <the ticket\'s customer>, <the order id>); '
                f'when found is not None, the id every later call takes is found["{arg}"].'
            )
    return ""


def _type_of(spec: dict) -> str:
    if allowed := spec.get("enum"):
        return "one of " + " | ".join(json.dumps(v) for v in allowed)
    return spec.get("type", "any")


def _write_note(tool: dict) -> str:
    """The hand-written note, unless it names a value this client's tool does not allow."""
    note = NOTES["writes"].get(tool["name"], "")
    allowed = {v for s in tool["inputSchema"].get("properties", {}).values() for v in s.get("enum", [])}
    if allowed and set(re.findall(r"\b[a-z]+(?:_[a-z]+)+\b", note)) - allowed - set(
        tool["inputSchema"]["properties"]
    ):
        return ""
    return note


def _own_words(tool: dict) -> str:
    said = tool.get("description", "").strip()
    return "" if said == tool["name"].replace("_", " ") else said


def read_example(tool: dict):
    known = NOTES["reads"].get(tool["name"])
    if known:
        return copy.deepcopy(known["example"])
    if tool.get("example") is not None:
        return copy.deepcopy(tool["example"])
    return _sample(tool.get("outputSchema") or {})


def _sample(schema: dict):
    kind = schema.get("type")
    kind = next((k for k in kind if k != "null"), None) if isinstance(kind, list) else kind
    if "enum" in schema:
        return schema["enum"][0]
    if kind == "object" or "properties" in schema:
        return {k: _sample(v) for k, v in schema.get("properties", {}).items()}
    if kind == "array":
        return [_sample(schema.get("items", {}))]
    return {"string": "text", "integer": 1, "number": 1, "boolean": False}.get(kind)


def common_cases(situation: dict) -> list[Check]:
    """Variations worth trying on any module, for the facts this client's services have."""
    found = []
    for number, (title, changes) in enumerate(NOTES["cases"].items(), 1):
        wanted = [Change(path=p, value=v) for p, v in changes.items()]
        if "reading.intent" not in changes and any(
            changes.get(f"reading.claims.{name}")
            for name in ("missing_parts", "defective", "wrong_item", "damaged_on_arrival")
        ):
            wanted.append(Change(path="reading.intent", value="refund"))
            wanted.extend(
                Change(path=f"reading.details.{key}", value=None)
                for key in (situation.get("reading") or {}).get("details") or {}
            )
        if all(c.path.startswith("refuse.") or _has(situation, c.path) for c in wanted):
            found.append(
                Check(id=f"P{number}", rule_ids=[], title=title, changes=wanted, first=[], after_approval=[])
            )
    return found


def _has(situation: dict, path: str) -> bool:
    spot = situation
    for name in path.split("."):
        if not isinstance(spot, dict) or name not in spot:
            return False
        spot = spot[name]
    return True


def starting_situation(tools: list[dict]) -> dict:
    """One ordinary case every check starts from and changes."""
    kind, payload = next(iter(NOTES["events"].items()))
    return {
        "virtual_now": NOTES["virtual_now"],
        "event": {"kind": kind, "payload": dict(payload)},
        "reading": {
            "intent": "refund", "order_number": "H-900", "email": None, "items": ["trail lamp"],
            "claims": {"unused": True, "defective": False, "damaged_on_arrival": False, "wrong_item": False,
                       "missing_parts": False, "injury_or_safety": False, "legal_threat": False,
                       "is_gift_recipient": False},
            "instruction_like_text": False,
        },
        "reads": {t["name"]: read_example(t) for t in tools if kind_of(t) == "read"},
        "refuse": {},
    }  # fmt: skip
