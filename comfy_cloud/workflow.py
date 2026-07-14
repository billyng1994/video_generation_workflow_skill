from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable


def load_workflow_json(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    return json.loads(p.read_text(encoding="utf-8"))


def save_workflow_json(path: str | Path, workflow: dict[str, Any]) -> None:
    p = Path(path)
    p.write_text(json.dumps(workflow, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def apply_node_overrides(
    workflow: dict[str, Any],
    overrides: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    for node_id, inputs in overrides.items():
        node = workflow.get(str(node_id))
        if not isinstance(node, dict):
            raise KeyError(f"Node id {node_id!r} not found in workflow")
        node_inputs = node.get("inputs")
        if not isinstance(node_inputs, dict):
            raise TypeError(f"Node {node_id!r} has no inputs dict")
        for k, v in inputs.items():
            node_inputs[k] = v
    return workflow


def parse_set_arg(raw: str) -> tuple[str, str, Any]:
    """
    Parses CLI override entries of the form:
      <node_id>.<input_key>=<value>

    Value parsing rules:
      - "true"/"false" -> bool
      - integers -> int
      - floats -> float
      - JSON objects/arrays via leading "json:" prefix, e.g. json:{"a":1}
      - otherwise -> string (verbatim)
    """
    if "=" not in raw:
        raise ValueError("Expected format <node_id>.<input_key>=<value>")
    left, value_raw = raw.split("=", 1)
    if "." not in left:
        raise ValueError("Expected format <node_id>.<input_key>=<value>")
    node_id, input_key = left.split(".", 1)

    v: Any
    if value_raw.lower() == "true":
        v = True
    elif value_raw.lower() == "false":
        v = False
    elif value_raw.startswith("json:"):
        v = json.loads(value_raw.removeprefix("json:"))
    else:
        try:
            v = int(value_raw)
        except ValueError:
            try:
                v = float(value_raw)
            except ValueError:
                v = value_raw
    return node_id, input_key, v


def build_overrides_from_set_args(set_args: Iterable[str]) -> dict[str, dict[str, Any]]:
    overrides: dict[str, dict[str, Any]] = {}
    for raw in set_args:
        node_id, input_key, value = parse_set_arg(raw)
        overrides.setdefault(str(node_id), {})[input_key] = value
    return overrides


@dataclass(frozen=True)
class OutputFile:
    filename: str
    subfolder: str | None = None
    type: str | None = None


def extract_output_files(obj: Any) -> list[OutputFile]:
    """
    Attempts to extract output file references from ComfyUI/Comfy Cloud job details.

    The cloud job schema may evolve; this walks the whole response and finds any
    dicts with a `filename` key.
    """
    out: list[OutputFile] = []

    def walk(x: Any) -> None:
        if isinstance(x, dict):
            if "filename" in x and isinstance(x.get("filename"), str):
                out.append(
                    OutputFile(
                        filename=x["filename"],
                        subfolder=x.get("subfolder") if isinstance(x.get("subfolder"), str) else None,
                        type=x.get("type") if isinstance(x.get("type"), str) else None,
                    )
                )
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(obj)

    seen: set[tuple[str, str | None, str | None]] = set()
    deduped: list[OutputFile] = []
    for f in out:
        key = (f.filename, f.subfolder, f.type)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(f)
    return deduped

