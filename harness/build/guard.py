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


def problems_in(source: str) -> list[str]:
    try:
        tree = ast.parse(source)
    except SyntaxError as e:
        return [f"line {e.lineno}: {e.msg}"]
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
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
