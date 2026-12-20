"""Refuses agent-written code that could reach anything but its arguments (D7, D33)."""

import ast

ALLOWED_IMPORTS = {
    "datetime",
    "math",
    "re",
    "decimal",
    "runtime.contract",
    "runtime.helpers",
    "runtime.world",
}
BANNED_NAMES = {
    "open", "eval", "exec", "compile", "__import__", "input", "globals", "locals", "vars", "getattr",
    "setattr", "delattr", "breakpoint", "exit", "quit", "print",
}  # fmt: skip
REQUIRED = {"customer_text": 2, "fetch": 3, "decide": 3, "on_error": 2}


def _claim_in_intent(node: ast.Compare) -> bool:
    """Catch complaint substring tests on intent, including the common local alias."""
    if not isinstance(node.left, ast.Constant) or node.left.value not in (
        "spoil",
        "spoiled",
        "missing",
        "damage",
        "damaged",
        "defect",
        "defective",
        "wrong",
    ):
        return False
    target = node.comparators[0]
    return isinstance(node.ops[0], (ast.In, ast.NotIn)) and (
        (isinstance(target, ast.Name) and target.id == "intent")
        or (isinstance(target, ast.Attribute) and target.attr == "intent")
    )


def problems_in(source: str) -> list[str]:
    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        return [f"line {e.lineno}: {e.msg}"]
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and _claim_in_intent(node):
            found.append(
                f"line {node.lineno}: check reading.claims for the complaint, "
                "not words in intent. A missing item can have intent refund and missing_parts=True."
            )
        elif isinstance(node, ast.Import):
            found += [f"import {a.name} is not allowed" for a in node.names if a.name not in ALLOWED_IMPORTS]
        elif isinstance(node, ast.ImportFrom) and (node.level or node.module not in ALLOWED_IMPORTS):
            found.append(f"import from {node.module} is not allowed")
        elif isinstance(node, ast.ImportFrom) and node.module == "runtime.world":
            found += [f"{a.name} is not allowed" for a in node.names if a.name != "WorldError"]
        elif isinstance(node, ast.Name) and (node.id in BANNED_NAMES or node.id.startswith("__")):
            found.append(f"line {node.lineno}: {node.id} is not allowed")
        elif isinstance(node, ast.Attribute) and node.attr.startswith("_"):
            found.append(f"line {node.lineno}: {node.attr} is not allowed")
        elif isinstance(node, ast.Attribute) and node.attr in {"now", "today", "utcnow"}:
            found.append(f"line {node.lineno}: use event['virtual_now'], never the machine's clock")
    defined = {n.name: len(n.args.args) for n in tree.body if isinstance(n, ast.FunctionDef)}
    for name, count in REQUIRED.items():
        if defined.get(name) != count:
            found.append(f"a plain function {name} with {count} arguments is required")
    return found


def unknown_tools(source: str, tools: list[dict]) -> list[str]:
    """Tools the file calls by name and this client does not have; the service would refuse each call."""
    known, found = {t["name"] for t in tools}, {}
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        named = [k.value for k in node.keywords if k.arg == "tool"]
        called = node.func.id if isinstance(node.func, ast.Name) else ""
        if called == "read":
            named += node.args[:1]
        elif called == "first_found":
            named += node.args[1:2]
        for value in named:
            if isinstance(value, ast.Constant) and isinstance(value.value, str) and value.value not in known:
                found[value.value] = (
                    f"line {node.lineno}: SERVICES has no tool {value.value}; leave that step out"
                )
    return list(found.values())
