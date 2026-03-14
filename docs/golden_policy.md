Implement a STRICT “Golden Policy Baseline” for ALL Policies (POL-*) in the platform, based on the Arabic guidance provided, but enforce it in ENGLISH for now. This includes:
(1) a PolicySpec schema emitted by the Planner, and
(2) enforceable QA rules in code that FAIL if the draft does not adhere.

A) Planner: PolicySpec JSON Schema
1) Create src/schemas/policy_spec.py (or policy_spec.json) defining a PolicySpec structure the Planner MUST output for any POL-* document.

Required fields:
- document_id (e.g., POL-06)
- document_type = "policy"
- title_en (string)
- version (string placeholder, e.g., "1.0")
- effective_date (string placeholder)
- owner (string placeholder)
- classification (string placeholder)
- toc_en: exactly these headings in this order:
  ["Objectives","Scope and Applicability","Policy Elements","Roles and Responsibilities","Policy Compliance","Exceptions"]
- objectives_en (string; must include CIA mention and regulatory compliance statement referencing NCA ECC control 1-3-1)
- scope_applicability_en (string; must state applies to all assets and all personnel; and that this policy is a main driver for all cyber policies/procedures/standards and an input to internal processes such as HR, vendor management, project mgmt, change mgmt)
- policy_elements: ordered list of elements:
  Each element:
  - element_no ("1","2","3", ...)
  - statement_en (string; MUST be normative "shall")
  - trace: list of { framework, control_id, source_ref } (must be non-empty for any “shall”)
- policy_subprograms: list of sub-items under element "2" (the policy suite), each with:
  - sub_no (e.g., "2-1"..."2-34")
  - name_en (string)
  - objective_en (string)
  - references (optional list of document_ids, e.g., POL-09, STD-26, PRC-33)
  Note: this list is the policy catalog (strategy, roles & responsibilities, risk management, IT projects, regulatory compliance, audit, HR, awareness, asset management, acceptable use, IAM, system protection, email, network, mobile, data protection, crypto, backups, vuln mgmt, pen test, logs & monitoring, incident mgmt, physical, appsec, resilience, third-party, cloud, social media, patching, hardening, malware, remote access, servers, databases).
- roles_responsibilities_en: structured list with subsections:
  - authority_owner_delegates (cyber supervisory committee creation; policy approval and delegation)
  - legal (NDA clauses enforceable)
  - internal_audit (review/audit of controls)
  - HR (apply workforce-related requirements)
  - cybersecurity (define/approve/publish/review/update policies & procedures)
  - other_departments (support, resources)
  - all_staff (awareness and compliance)
- compliance_en: numbered list of exactly 3 clauses:
  1) cybersecurity ensures continuous compliance
  2) all staff must comply
  3) violations may lead to disciplinary action
- exceptions_en (string; must state: no bypass without prior official authorization from Cybersecurity or Cyber Supervisory Committee)
- closing_note_en (string; must state policies/standards are approved and in force)

2) Update src/planner.py:
- If document_id startswith "POL-", Planner MUST output PolicySpec (not the generic DocumentSpec).
- Objectives section must explicitly reference regulatory requirement: NCA ECC control 1-3-1 (or the correct control ID present in your retrieved corpus).
- Keep retrieval_filters frameworks as per current platform defaults (all NCA + NIST), but drafting for policies MUST follow this baseline structure.

B) Drafting: enforce Golden Policy Baseline structure (English output)
1) Update src/drafting.py:
- If document_type == "policy", generate the draft strictly in this order:
  i) Cover header block (Title, ID, Version, Effective Date, Owner, Classification)
  ii) Table of Contents with exactly the 6 headings listed above
  iii) "Objectives" section: includes CIA + explicit statement that compliance with relevant regulatory requirements is mandatory and references NCA ECC control 1-3-1
  iv) "Scope and Applicability" section: applies to all information/technology assets and all personnel; states this policy drives all cyber policies/procedures/standards and feeds internal processes (HR, vendor management, project mgmt, change mgmt)
  v) "Policy Elements" section:
     - must include at minimum elements 1, 2, and 3:
       1) Cybersecurity function defines and documents cyber requirements/policies/programs based on risk assessment; approved by the Authority/Authorized Official (or delegate); communicated to relevant parties.
       2) Cybersecurity function develops and implements the cyber policy suite (list items 2-1..2-34 with objectives).
       3) Cybersecurity has the right to access information and collect evidence to verify compliance.
     - All “shall” statements must be testable and traced to retrieved NCA controls.
  vi) "Roles and Responsibilities" section: include the structured role groups listed above (authority, legal, internal audit, HR, cybersecurity, other departments, all staff)
  vii) "Policy Compliance" section: exactly 3 numbered clauses (continuous compliance, staff obligation, disciplinary)
  viii) "Exceptions" section: prohibition of bypass without prior official authorization (cybersecurity or supervisory committee)
  ix) "Note" / closing note: policies and standards are approved and in force
  x) "Control Traceability Annex" as a markdown table mapping each “shall” policy element to (framework, control_id, source_ref)

2) Traceability rules for policies:
- Any sentence containing “shall” MUST have at least one NCA trace entry (from any NCA framework selected).
- Do not fabricate control IDs. Only cite controls that exist in retrieval packet.
- Dedupe keys must be (framework, control_id).

C) QA / Review: enforceable checks (hard fail)
1) Create src/review_policy.py or extend src/review.py with policy-specific review:
review_policy(policy_spec, draft_markdown, traceability, retrieval_packet) -> review_result

Mandatory checks (FAIL if any false):
- required_sections_present_and_ordered: all baseline sections exist and appear in the required order
- toc_exact: TOC exists with exactly the 6 headings
- objectives_has_cia_and_regulatory: objectives mention Confidentiality/Integrity/Availability and references regulatory compliance + ECC control 1-3-1
- scope_has_driver_statement: scope states it drives all cyber policies/procedures/standards and feeds internal processes (HR/vendor/projects/change)
- policy_elements_minimum: includes elements 1,2,3 with “shall” language and traceability
- subprogram_catalog_present: includes the 2-1..2-34 policy suite list with short objectives (can be concise, but must exist)
- roles_responsibilities_present: includes required role groups (authority/legal/audit/HR/cyber/other depts/staff)
- compliance_exact_3: compliance section includes exactly 3 numbered clauses including disciplinary clause
- exceptions_blocking_clause_present: “no bypass without prior authorization” clause present
- every_shall_backed_by_nca: shall_count <= nca_trace_count across selected NCA frameworks
- no_unknown_controls: all traced controls exist in retrieval packet
- closing_note_present: “approved and in force” note present

2) Update POST /review?doc_id=POL-xx:
- If document_type=="policy", run review_policy and block translation unless pass==true.

3) Update UI:
- For POL-* documents, show “Policy QA” pass/fail and top findings.

Acceptance:
- /draft and /review for POL-01 or POL-06 produce a policy (high-level, not procedural) that matches the baseline structure and passes QA.
- Any deviation (missing TOC headings, missing policy elements 1-3, missing 2-1..2-34 catalog, missing exceptions clause, “shall” without NCA trace) causes QA FAIL.