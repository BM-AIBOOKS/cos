"""
Swimlane Agent — analyses a procedure draft and produces a structured swimlane spec.

The agent decides:
  - Which rows (actors) to show — consolidates similar roles, caps at 5
  - Which columns (phases) to use — omits empty phases, caps at 6
  - Node shapes: "start" | "process" | "decision" | "end"
  - Edges with optional condition labels (Yes / No for decision branches)

The spec is consumed by renderer._render_swimlane_from_spec() to produce
a proper grid-based swimlane diagram in the DOCX.
"""
import json
from dataclasses import dataclass
from openai import OpenAI

from ..config import OPENAI_API_KEY, DRAFT_MODEL
from ..models import ProcedureDraftOutput


# ── JSON schema returned by the LLM ──────────────────────────────────────────

_SWIMLANE_SCHEMA = {
    "name": "SwimlaneSpec",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "rows": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id":    {"type": "string"},
                        "label": {"type": "string"},
                    },
                    "required": ["id", "label"],
                    "additionalProperties": False,
                },
            },
            "columns": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id":    {"type": "string"},
                        "label": {"type": "string"},
                    },
                    "required": ["id", "label"],
                    "additionalProperties": False,
                },
            },
            "nodes": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "id":     {"type": "string"},
                        "label":  {"type": "string"},
                        "shape":  {"type": "string", "enum": ["start", "process", "decision", "end"]},
                        "row_id": {"type": "string"},
                        "col_id": {"type": "string"},
                    },
                    "required": ["id", "label", "shape", "row_id", "col_id"],
                    "additionalProperties": False,
                },
            },
            "edges": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "from_id": {"type": "string"},
                        "to_id":   {"type": "string"},
                        "label":   {"type": "string"},
                    },
                    "required": ["from_id", "to_id", "label"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["title", "rows", "columns", "nodes", "edges"],
        "additionalProperties": False,
    },
}


# ── Data classes for the spec ─────────────────────────────────────────────────

@dataclass
class SwimlaneRow:
    id: str
    label: str

@dataclass
class SwimlaneColumn:
    id: str
    label: str

@dataclass
class SwimlaneNode:
    id: str
    label: str
    shape: str   # "start" | "process" | "decision" | "end"
    row_id: str
    col_id: str

@dataclass
class SwimlaneEdge:
    from_id: str
    to_id: str
    label: str = ""

@dataclass
class SwimlaneSpec:
    title: str
    rows: list
    columns: list
    nodes: list
    edges: list


# ── Agent ─────────────────────────────────────────────────────────────────────

class SwimlaneAgent:
    """
    LLM agent that reads a ProcedureDraftOutput and returns a SwimlaneSpec
    with intelligently chosen rows, columns, node shapes and edges.
    """

    def __init__(self):
        self._client = OpenAI(api_key=OPENAI_API_KEY)

    def generate(self, draft: ProcedureDraftOutput) -> "SwimlaneSpec | None":
        print(f"[SwimlaneAgent] Analysing procedure: {draft.title_en}")

        steps_summary = [
            {
                "step_no": step.step_no,
                "phase":   phase.phase_name,
                "actor":   step.actor,
                "action":  step.action[:120],
            }
            for phase in draft.phases
            for step in phase.steps
        ]

        system_msg = """\
You are a professional process analyst producing a swimlane diagram specification
for a cybersecurity procedure document.

A swimlane diagram has:
  ROWS    = one lane per actor / role / department
  COLUMNS = one column per phase / stage of the process
  NODES   = individual process steps placed in the correct (row × column) cell
  EDGES   = directed arrows showing execution order

OUTPUT RULES:
1. rows — Use only actors that actually perform steps. Consolidate near-identical role
   names into one row (e.g. "Senior Security Analyst" + "Security Analyst" → "Security Team").
   Maximum 5 rows. Use short, clear labels (≤ 22 chars).

2. columns — Derive from the procedure phases. Omit any phase that has zero steps placed
   in it after consolidation. Maximum 6 columns. Labels ≤ 22 chars.

3. nodes — One node per meaningful step. Rules for shape:
     "start"    — the single first node that begins the flow (oval, shaded)
     "end"      — the single last node that ends the flow (oval, shaded)
     "decision" — a step that tests a condition and has TWO outgoing edges with
                  "Yes" / "No" (or "Pass" / "Fail") labels. Use for steps that
                  contain words like: verify, check, validate, test, assess,
                  approved, pass, fail, complete?, review result.
     "process"  — all other steps (rectangle)
   Maximum 20 nodes total. Summarise minor preparatory micro-steps into one node.
   Node labels: imperative verb phrase, ≤ 28 chars.
   Node ids: short alphanumeric e.g. "N1", "N2".
   row_id and col_id MUST exactly match an id in rows[] and columns[].

4. edges — Reflect actual execution sequence.
   - Unconditional arrows: label = ""
   - Decision branches:   label = "Yes" or "No"  (decision node → two outgoing)
   - Loops/retries:       allowed (e.g. fail branch looping back to an earlier node)
   Every node except "end" must have at least one outgoing edge.
   Every node except "start" must have at least one incoming edge.
"""

        user_payload = {
            "procedure_title": draft.title_en,
            "objective":       draft.objective_en[:300],
            "defined_roles":   [r.role_title for r in draft.roles_responsibilities],
            "phases":          [ph.phase_name for ph in draft.phases],
            "steps":           steps_summary,
        }

        try:
            resp = self._client.chat.completions.create(
                model=DRAFT_MODEL,
                messages=[
                    {"role": "system", "content": system_msg},
                    {"role": "user",   "content": (
                        "Analyse the procedure and produce the swimlane spec. "
                        "Consolidate actors, assign correct shapes, connect all nodes with edges. "
                        "Output valid JSON matching the schema."
                    )},
                    {"role": "user",   "content": json.dumps(user_payload)},
                ],
                response_format={"type": "json_schema", "json_schema": _SWIMLANE_SCHEMA},
                temperature=0.2,
            )

            raw = json.loads(resp.choices[0].message.content)

            rows    = [SwimlaneRow(**r) for r in raw["rows"]]
            columns = [SwimlaneColumn(**c) for c in raw["columns"]]
            nodes   = [SwimlaneNode(**n) for n in raw["nodes"]]
            edges   = [SwimlaneEdge(**e) for e in raw["edges"]]

            spec = SwimlaneSpec(
                title=raw["title"],
                rows=rows, columns=columns, nodes=nodes, edges=edges,
            )
            print(f"[SwimlaneAgent] Spec: {len(rows)} rows × {len(columns)} cols | "
                  f"{len(nodes)} nodes | {len(edges)} edges.")
            return spec

        except Exception as exc:
            print(f"[SwimlaneAgent] Failed ({exc}); caller will use fallback renderer.")
            return None
