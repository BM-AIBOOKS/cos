"""
Diagram Agent — generates and validates Mermaid diagrams for procedure documents.

Each procedure requires two mandatory diagrams:
  1. Swimlane diagram  (flowchart LR) — which actor performs each step
  2. Flowchart diagram (flowchart TD) — decision logic and process flow

Usage:
  Primary:  Diagrams are embedded in the main procedure draft (draft_procedure).
  Fallback: This agent is called when QA detects missing or invalid diagrams.

Both diagrams use Mermaid syntax and are rendered as formatted code blocks
in the DOCX output with a note to paste into mermaid.live for visualization.
"""
import json
from openai import OpenAI

from ..config import OPENAI_API_KEY, ENRICH_MODEL
from ..models import ProcedurePhase, ProcedureRoleItem


_DIAGRAM_SCHEMA = {
    "name": "DiagramOutput",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "swimlane_diagram": {"type": "string"},
            "flowchart_diagram": {"type": "string"},
        },
        "required": ["swimlane_diagram", "flowchart_diagram"],
        "additionalProperties": False,
    },
}


def validate_mermaid(diagram: str, direction: str | None = None) -> bool:
    """
    Basic syntactic validation of a Mermaid diagram string.
    Returns True if the diagram appears structurally valid.
    """
    if not diagram or not diagram.strip():
        return False
    first_line = diagram.strip().split("\n")[0].lower()
    if not (first_line.startswith("flowchart") or first_line.startswith("graph")):
        return False
    if direction and direction.lower() not in first_line:
        return False
    return "-->" in diagram or "---" in diagram


class DiagramAgent:
    """
    Fallback diagram generation agent for PRC-* procedure documents.

    Called when the primary drafter produces diagrams that fail QA validation.
    Generates both swimlane and flowchart Mermaid diagrams from the procedure's
    phases, steps, and role definitions.
    """

    def __init__(self):
        self._client = OpenAI()

    def generate(
        self,
        title: str,
        phases: list[ProcedurePhase],
        roles: list[ProcedureRoleItem],
        topic: str,
    ) -> tuple[str, str]:
        """
        Generate swimlane and flowchart Mermaid diagrams.
        Returns (swimlane_mermaid, flowchart_mermaid).
        """
        print(f"[DiagramAgent] Generating diagrams for: {title}")

        steps_summary = [
            {
                "step_no": step.step_no,
                "phase":   phase.phase_name,
                "actor":   step.actor,
                "action":  step.action[:120],
            }
            for phase in phases
            for step in phase.steps
        ]
        roles_list = [r.role_title for r in roles]

        system_msg = """\
You generate Mermaid diagram code for cybersecurity procedure documents.
Produce TWO diagrams — both must be syntactically valid Mermaid.

DIAGRAM 1 — SWIMLANE (flowchart LR):
  Show each actor/role as a named subgraph.
  Place each step as a node inside the responsible actor's subgraph.
  Connect steps with arrows showing sequence across lanes.
  Template:
    flowchart LR
      subgraph ActorA["Actor A"]
        A1["1. First step"]
        A3["3. Third step"]
      end
      subgraph ActorB["Actor B"]
        A2["2. Second step"]
      end
      A1 --> A2 --> A3

DIAGRAM 2 — FLOWCHART (flowchart TD):
  Top-down process flow with decision diamonds.
  Include Start, decision points, action nodes, and End.
  Use -->|Yes| and -->|No| for decision branches.
  Template:
    flowchart TD
      Start([Start]) --> CheckPrereq{Prerequisites met?}
      CheckPrereq -->|Yes| Execute["Execute procedure"]
      CheckPrereq -->|No| Resolve["Resolve missing prerequisites"]
      Resolve --> CheckPrereq
      Execute --> Verify{Verification passed?}
      Verify -->|Yes| Collect["Collect evidence"]
      Verify -->|No| Remediate["Remediate and retry"]
      Remediate --> Verify
      Collect --> End([Complete])

MERMAID SYNTAX RULES (CRITICAL — violations cause rendering failures):
- Node IDs: alphanumeric + underscores only — NO spaces, NO hyphens in IDs
- Node labels with spaces: use double quotes — A1["My Label"]
- Subgraph IDs: alphanumeric only — subgraph SecurityTeam["Security Team"]
- Decision nodes: curly braces — D1{Is valid?}
- Round terminals: D1([Start]) or D1([End])
- Keep labels ≤ 35 characters
- Do NOT use apostrophes or special characters inside labels
- Maximum 20 nodes per diagram to keep it readable
"""

        user_payload = {
            "procedure_title": title,
            "topic":           topic,
            "roles":           roles_list,
            "steps":           steps_summary,
        }

        resp = self._client.chat.completions.create(
            model=ENRICH_MODEL,
            messages=[
                {"role": "system", "content": system_msg},
                {"role": "user",   "content": (
                    "Generate the swimlane (flowchart LR) and flowchart (flowchart TD) "
                    "Mermaid diagrams. Use the procedure steps and roles provided."
                )},
                {"role": "user",   "content": json.dumps(user_payload)},
            ],
            response_format={"type": "json_schema", "json_schema": _DIAGRAM_SCHEMA},
            temperature=0.3,
        )

        raw       = json.loads(resp.choices[0].message.content)
        swimlane  = raw["swimlane_diagram"]
        flowchart = raw["flowchart_diagram"]

        if not validate_mermaid(swimlane, "lr"):
            print("[DiagramAgent] WARNING: Swimlane diagram may have invalid Mermaid syntax.")
        if not validate_mermaid(flowchart, "td"):
            print("[DiagramAgent] WARNING: Flowchart diagram may have invalid Mermaid syntax.")

        print(f"[DiagramAgent] Done: swimlane {len(swimlane)} chars, "
              f"flowchart {len(flowchart)} chars.")
        return swimlane, flowchart
