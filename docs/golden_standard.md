Update the “Golden Standard Baseline” so that ALL standard generation (STD-*) is ENGLISH (structure, headings, schema fields, drafting, and QA). Implement it strictly in the platform.

Implement a STRICT “Golden Standard Baseline (English)” for ALL Standards (STD-*), including:
(1) a StandardSpec JSON schema emitted by the Planner, and
(2) enforceable QA rules in code that FAIL if the draft does not adhere.

A) Planner: StandardSpec JSON Schema (English)
1) Create src/schemas/standard_spec.py (or standard_spec.json) defining the StandardSpec structure the Planner MUST output for any STD-* document.

Required fields:
- document_id (e.g., STD-16)
- document_type = "standard"
- title_en (string)
- version (string placeholder, e.g., "1.0")
- effective_date (string placeholder)
- owner (string placeholder)
- classification (string placeholder)

- toc_en: EXACTLY these headings in this order:
  ["Objectives","Scope and Applicability","Standards Requirements","Roles and Responsibilities","Update and Review","Compliance with the Standard"]

- definitions: list of { term_en, description_en } (min_items = 5 by default)

- objectives_en (string):
  Must include CIA wording (Confidentiality, Integrity, Availability) AND an explicit regulatory compliance statement referencing NCA ECC (and relevant NCA catalogs).

- scope_en (string):
  Must state applicability to all employees/contractors/service providers/consultants/visitors (as relevant) AND all information/technology assets/systems (as relevant).

- exceptions_en (string; MUST include this exact meaning):
  “Any exception to this standard must be approved in writing by the Cybersecurity Department according to the approved exception and risk acceptance process.”

- domains: list of domain blocks (min_items = 3 by default)
  Each domain block:
  - domain_number (int starting 1..n)
  - title_en (string)
  - objective_en (string)
  - potential_risks_en (string)
  - requirements: list of requirement objects (min_items = 2)
    Each requirement:
    - req_id (string like "1.1","1.2")
    - statement_en (string; MUST be testable and MUST contain "shall" for mandatory requirements)
    - placeholders: list[str] (may be empty)
    - trace: list of { framework, control_id, source_ref } (must be non-empty for any “shall”)

- roles_responsibilities_en: list of { item_no: "1-"|"2-"|"3-", text_en }
  Must follow the 3-line pattern:
  1- Document Sponsor/Owner
  2- Review and Update Owner
  3- Implementation Owner (IT/OT/etc.)

- review_update_en (string):
  Must mention periodic review OR event-driven review, and MUST include triggers:
  - major technology changes
  - changes in policies/procedures
  - regulatory/legislative changes

- compliance_en: list of numbered clauses (min_items = 3)
  Must include:
  1) cybersecurity ensures continuous compliance
  2) all staff must comply
  3) violations may lead to disciplinary action

- closing_note_en (string):
  Must include the meaning:
  “Only the latest standards published/approved by the organization are considered official and applicable.”

2) Update src/planner.py:
- If document_id startswith "STD-", Planner MUST output StandardSpec (not the generic DocumentSpec).
- Populate placeholders for fields if entity values are unknown.
- Domains, definitions, and requirement templates should be created using the existing retrieval + domain hints logic.
- Keep retrieval_filters frameworks as per current platform defaults (all NCA + NIST), but drafting for standards MUST follow the baseline structure below.

B) Drafting: enforce Golden Standard Baseline structure (English output)
1) Update src/drafting.py:
- If document_type == "standard", generate the draft strictly in this order (English baseline):
  i) Cover header block (Title, Document ID, Version, Effective Date, Owner, Classification)
  ii) "Table of Contents" with exactly 6 headings:
      1. Objectives
      2. Scope and Applicability
      3. Standards Requirements
      4. Roles and Responsibilities
      5. Update and Review
      6. Compliance with the Standard
  iii) "Definitions and Terms" table with at least 5 terms
  iv) "Objectives" section: include CIA wording + explicit regulatory/ECC linkage paragraph
  v) "Scope and Applicability" section: include applicability + EXACT exceptions clause
  vi) "Standards Requirements" section:
      - must include >=3 domain blocks
      - each domain block must contain, in this exact order:
        - Objective:
        - Potential Risks:
        - Required Controls / Requirements:
          with numbered requirements 1.1, 1.2 etc.
      - Requirements MUST be testable and use “shall”.
  vii) "Roles and Responsibilities" section: numbered list (1-, 2-, 3-)
  viii) "Update and Review" paragraph (periodic + triggers)
  ix) "Compliance with the Standard" numbered list 1-,2-,3- (incl disciplinary clause)
  x) "Note" closing note (latest approved standards are official)
  xi) "Control Traceability Annex" as a markdown table mapping each “shall” requirement to (framework, control_id, source_ref)

2) Traceability rules for standards:
- Any requirement containing “shall” MUST have at least one NCA trace entry from retrieved controls (from any selected NCA framework).
- No fabricated control IDs. Trace must reference only controls present in retrieval packet.
- Dedupe keys must be (framework, control_id).

C) QA / Review: enforceable checks (hard fail)
1) Create src/review_standard.py or extend src/review.py with a standard-specific reviewer:
review_standard(standard_spec, draft_markdown, traceability, retrieval_packet) -> review_result

Mandatory checks (FAIL if any false):
- required_sections_present_and_ordered: all baseline sections exist and appear in the required order
- toc_exact: TOC exists with exactly the 6 headings (English text)
- definitions_min_5: at least 5 terms
- domains_min_3: at least 3 domain blocks in “Standards Requirements”
- each_domain_has_objective_risks_requirements: enforce all 3 subparts in order
- requirements_numbering_ok: req IDs are "N.M" sequential within each domain
- every_shall_backed_by_nca: count “shall” and ensure each maps to an NCA trace entry (framework startswith "NCA_")
- no_unknown_controls: every traced control must exist in retrieval packet
- exceptions_clause_present: exact exceptions clause present in scope section
- roles_responsibilities_format: includes 1-,2-,3-
- compliance_has_3: compliance section has 3 numbered statements including disciplinary clause
- closing_note_present: contains the final note about latest approved standards being official

2) Update POST /review?doc_id=STD-xx:
- If document_type=="standard", run review_standard and block translation unless pass==true.

3) Update UI:
- For STD-* documents, show a “Standard QA” result panel with pass/fail and the first 10 findings.

Acceptance:
- Running /draft and /review for STD-16 produces a standard that looks and feels like the golden baseline (English) at minimum.
- Any deviation (missing TOC headings, <5 definitions, <3 domain blocks, missing exceptions clause, “shall” without NCA trace) causes QA FAIL.