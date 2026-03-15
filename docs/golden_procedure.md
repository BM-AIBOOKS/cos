# Golden Procedure Baseline — PRC-* Documents

## Purpose

The Golden Procedure Baseline defines the mandatory structural and content requirements
for all PRC-* cybersecurity procedure documents produced by the AutoAlign Policy Factory.

Procedures operationalize the **HOW** — translating Policy (WHY) and Standard (WHAT)
into step-by-step instructions executable by technical and operations teams.

---

## Document Hierarchy Position

```
Policy (WHY)  →  Standard (WHAT)  →  Procedure (HOW)
   POL-*              STD-*              PRC-*
```

Every PRC-* document must reference:
- `parent_policy_id` — the governing policy (e.g. POL-01)
- `parent_standard_id` — the mandating standard (e.g. STD-01)

---

## Mandatory Table of Contents (9 Sections)

| # | Section |
|---|---------|
| 1 | Objective |
| 2 | Scope |
| 3 | Roles and Responsibilities |
| 4 | Prerequisites |
| 5 | Tools Required |
| 6 | Step-by-Step Implementation |
| 7 | Verification Procedures |
| 8 | Logging and Evidence Collection |
| 9 | Exception Handling |

---

## Section Requirements

### 1. Objective
- Non-empty, substantive (minimum 80 characters)
- States the specific security goal this procedure achieves
- References applicable NCA ECC control or sub-program
- Links to parent policy and standard IDs

### 2. Scope
- Identifies target systems, environments, and asset types
- Identifies personnel roles who execute or are subject to this procedure
- Specifies any exclusions

### 3. Roles and Responsibilities
- **Minimum 3 roles**
- Mandatory roles:
  - Security / Cybersecurity Team
  - IT Operations / System Administrators
  - System / Asset Owners
- Each role must have at least 2 responsibilities listed
- Rendered as a 2-column table: Role | Responsibilities

### 4. Prerequisites
- **Minimum 3 items**
- Covers: access permissions, system states, tool availability, approval requirements
- Written as actionable items ("Ensure X is configured before starting")

### 5. Tools Required
- **Minimum 1 tool** with specific name and version
- Covers: CLI tools, configuration management platforms, SIEM, ticketing systems

### 6. Step-by-Step Implementation
- **Minimum 2 phases** (typical: Preparation → Implementation → Verification)
- **Minimum 5 total steps** across all phases
- Each step must specify:
  - `step_no` — sequential identifier (e.g. "1", "1.1", "2")
  - `actor` — role performing the step
  - `action` — imperative instruction
  - `expected_output` — observable, verifiable result
  - `code_block` — CLI command, script, or config snippet (empty string if N/A)
  - `citations` — chunk_ids from retrieved control bundles

#### Swimlane Diagram (MANDATORY)
- **Mermaid `flowchart LR`** syntax
- Each actor/role represented as a named subgraph
- Steps placed as nodes inside responsible actor's subgraph
- Sequential arrows connecting steps across lanes

#### Flowchart Diagram (MANDATORY)
- **Mermaid `flowchart TD`** syntax
- Top-down operational logic
- Includes decision diamonds (prerequisites met? verification passed?)
- Includes remediation paths (No branch → fix → retry)
- Includes Start and End terminals

### 7. Verification Procedures
- **Minimum 3 verification checks**
- Each check must specify:
  - `check_id` — "V1", "V2", etc.
  - `description` — what is being verified
  - `method` — manual | automated | audit review
  - `expected_result` — pass criteria
  - `evidence_artifact` — specific artifact name/path

### 8. Logging and Evidence Collection
- **Minimum 2 evidence artifacts**
- Specific: log file paths, report names, screenshot descriptions, config exports
- Artifacts must be retainable for audit purposes

### 9. Exception Handling
- **Substantive paragraph (minimum 80 characters)**
- Must cover:
  - Escalation path when procedure cannot be completed
  - Risk acceptance process and approvals required
  - Rollback or compensating control procedures
  - Contact information for security team escalation

---

## Diagram Requirements (Mermaid Syntax Rules)

### Critical Syntax Rules
- Node IDs: alphanumeric + underscores ONLY — NO spaces, NO hyphens
- Node labels with spaces: use double quotes — `A1["My Label"]`
- Subgraph IDs: alphanumeric only — `subgraph SecurityTeam["Security Team"]`
- Decision nodes: curly braces — `D1{Decision?}`
- Terminal nodes: round brackets — `T1([Start])` or `T2([End])`
- Labels: maximum 35 characters
- No apostrophes or special characters inside labels
- Maximum ~20 nodes per diagram for readability

### Swimlane Example
```
flowchart LR
  subgraph SecTeam["Security Team"]
    S1["1. Define requirements"]
    S4["4. Validate output"]
  end
  subgraph ITOps["IT Operations"]
    S2["2. Configure control"]
    S3["3. Run verification"]
  end
  S1 --> S2 --> S3 --> S4
```

### Flowchart Example
```
flowchart TD
  Start([Start]) --> CheckAccess{Access verified?}
  CheckAccess -->|Yes| Configure["Configure control"]
  CheckAccess -->|No| RequestAccess["Request access"]
  RequestAccess --> CheckAccess
  Configure --> Test{Test passed?}
  Test -->|Yes| Collect["Collect evidence"]
  Test -->|No| Remediate["Remediate and retest"]
  Remediate --> Test
  Collect --> End([Procedure Complete])
```

---

## Anti-Hallucination Rules

1. Step `citations[]` must contain real `chunk_id` values from the retrieved bundle.
2. Do not fabricate chunk_ids, control_ids, or NCA references.
3. At least 30% of steps must carry citations to control bundles.
4. All cited chunk_ids must resolve to real bundles in the retrieval set.

---

## QA Gates (16 Deterministic Checks)

| Gate | Check | Severity |
|------|-------|----------|
| 1 | `document_type` = "procedure" | FAIL |
| 2 | `objective_en` non-empty and > 80 chars | WARN |
| 3 | `scope_en` mentions systems or personnel | FAIL |
| 4 | `roles_responsibilities` ≥ 3 roles with responsibilities | FAIL |
| 5 | `prerequisites` ≥ 3 items | FAIL |
| 6 | `tools_required` ≥ 1 item | FAIL |
| 7 | `phases` ≥ 2 phases | FAIL |
| 8 | Total steps ≥ 5 across all phases | FAIL |
| 9 | Each step: `action` and `expected_output` non-empty | FAIL |
| 10 | All `citations` resolve to real bundle chunk_ids | FAIL |
| 11 | ≥ 30% of steps carry citations | WARN |
| 12 | `verification_checks` ≥ 3, each with `evidence_artifact` | FAIL |
| 13 | `evidence_collection` ≥ 2 artifacts | FAIL |
| 14 | `exception_handling_en` non-empty and > 80 chars | FAIL / WARN |
| 15 | `swimlane_diagram` present, valid Mermaid, has arrows | FAIL |
| 16 | `flowchart_diagram` present, valid Mermaid, distinct from swimlane | FAIL |

---

## Traceability

The procedure traceability annex contains two tables:

### 1. Step-Level Traceability
| Step | Phase | Actor | Action (excerpt) | Control IDs | Framework | NCA ID | Rerank Score |

### 2. Cross-Document Control Coverage
| Control ID | Source Framework | Control Title | NCA ID | Procedure Steps |

---

## Pipeline Flow (PRC-* documents)

```
retrieve_nca(25/query) + retrieve_nist(10/query)
    ↓
rerank_with_scores(top_k=40)
    ↓
EnrichmentAgent.enrich()
    ↓
GapAnalysisAgent.analyze()          ← Agent 2: fills missing implementation detail
    ↓
DraftingAgent.draft_procedure()     ← Agent 6: generates full procedure
    ↓
review_procedure() [16 QA gates]
    ↓ (FAIL — diagram gates only)
DiagramAgent.generate()             ← targeted repair for invalid diagrams
    ↓ (FAIL — other gates)
Re-draft with qa_findings (max 2 retries)
    ↓
render_procedure()                  → DOCX + traceability annex
```
