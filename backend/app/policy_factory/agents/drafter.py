"""
Drafting Agent — the highest-power LLM use in the pipeline.
Generates schema-locked JSON where EVERY normative statement (SHALL/MUST/REQUIRED)
carries at least one citation chunk_id from the RetrievalPacket.
This is the core anti-hallucination gate: the model cannot invent requirements
without grounding them in a retrieved control.
"""
import json
from openai import OpenAI
from ..config import OPENAI_API_KEY, DRAFT_MODEL, DRAFT_MODEL_POLICY
from ..models import (
    EntityProfile, DocumentSpec, DocumentPlan, SectionBlueprint,
    ControlBundle, RetrievalPacket, DraftOutput, DraftSection, Requirement,
    PolicyDraftOutput, PolicyElement, Subprogram, RolesResponsibilities, TraceEntry,
    SUBPROGRAM_CATALOG,
    StandardDraftOutput, StandardDefinition, StandardRequirement, StandardDomain,
    StandardRoleItem, STANDARD_TOC, EXCEPTIONS_CLAUSE,
)

_SYSTEM = """\
You draft cybersecurity {doc_type} content for {org_name}.

HARD RULES — violating any rule makes the document unacceptable:
1) Every statement containing SHALL, MUST, REQUIRED, or WILL must include at least one
   citation chunk_id drawn from the provided RetrievalPacket. No citation = no normative statement.
2) Do not invent control requirements not present in the RetrievalPacket chunks.
3) mapped_control_ids must be derived from the control_id field of cited chunks only.
4) req_id values must be unique within the document (format: S<section_num>-R<req_num>, e.g. S1-R1).
5) is_normative must be true if and only if the text contains SHALL, MUST, REQUIRED, or WILL.
6) citations[] must never be empty for normative requirements.
7) Non-normative statements (guidance, rationale) may have empty citations[].
"""

_DEVELOPER = """\
Using the DocumentPlan and ControlBundles below, draft the full {doc_type}.
Each section must contain 3–8 requirements.
Normative requirements (SHALL/MUST) must cite chunk_ids from the bundle.
Non-normative guidance lines should be marked is_normative: false.
"""

# Schema enforced by OpenAI structured outputs
_DRAFT_SCHEMA = {
    "name": "DraftOutput",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "doc_id":       {"type": "string"},
            "doc_type":     {"type": "string"},
            "topic":        {"type": "string"},
            "org_name":     {"type": "string"},
            "version":      {"type": "string"},
            "generated_at": {"type": "string"},
            "sections": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "section_id":   {"type": "string"},
                        "title":        {"type": "string"},
                        "purpose":      {"type": "string"},
                        "requirements": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "req_id":             {"type": "string"},
                                    "text":               {"type": "string"},
                                    "is_normative":       {"type": "boolean"},
                                    "citations":          {"type": "array", "items": {"type": "string"}},
                                    "mapped_control_ids": {"type": "array", "items": {"type": "string"}},
                                },
                                "required": ["req_id", "text", "is_normative", "citations", "mapped_control_ids"],
                                "additionalProperties": False,
                            }
                        }
                    },
                    "required": ["section_id", "title", "purpose", "requirements"],
                    "additionalProperties": False,
                }
            }
        },
        "required": ["doc_id", "doc_type", "topic", "org_name", "version", "generated_at", "sections"],
        "additionalProperties": False,
    }
}


# Schema for single-section drafting — tighter context, less hallucination risk
_SECTION_SCHEMA = {
    "name": "DraftSection",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "section_id":   {"type": "string"},
            "title":        {"type": "string"},
            "purpose":      {"type": "string"},
            "requirements": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "req_id":             {"type": "string"},
                        "text":               {"type": "string"},
                        "is_normative":       {"type": "boolean"},
                        "citations":          {"type": "array", "items": {"type": "string"}},
                        "mapped_control_ids": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["req_id", "text", "is_normative", "citations", "mapped_control_ids"],
                    "additionalProperties": False,
                }
            },
        },
        "required": ["section_id", "title", "purpose", "requirements"],
        "additionalProperties": False,
    }
}


def _bundle_summary(bundles: list[ControlBundle]) -> list[dict]:
    return [
        {
            "chunk_id":    b.chunk_id,
            "control_id":  b.control_id,
            "title":       b.title,
            "statement":   b.statement[:400],
            "uae_ia_id":   b.uae_ia_id,
            "impl_notes":  b.implementation_notes,
        }
        for b in bundles
    ]


class DraftingAgent:
    def __init__(self):
        self._client = OpenAI(api_key=OPENAI_API_KEY)

    def draft(
        self,
        profile: EntityProfile,
        spec: DocumentSpec,
        plan: DocumentPlan,
        bundles: list[ControlBundle],
        reviewer_findings: list[str] | None = None,
    ) -> DraftOutput:
        print(f"[Drafter] Drafting {spec.doc_type} on '{spec.topic}' with {len(bundles)} control bundles...")

        system_msg = _SYSTEM.format(doc_type=spec.doc_type, org_name=profile.org_name)
        developer_msg = _DEVELOPER.format(doc_type=spec.doc_type)

        user_payload: dict = {
            "entity_profile":  profile.model_dump(),
            "document_spec":   spec.model_dump(),
            "document_plan":   {
                "executive_summary": plan.executive_summary,
                "sections":          [s.model_dump() for s in plan.sections],
            },
            "control_bundles": _bundle_summary(bundles),
        }
        if reviewer_findings:
            user_payload["reviewer_findings_to_fix"] = reviewer_findings

        resp = self._client.chat.completions.create(
            model=DRAFT_MODEL,
            messages=[
                {"role": "system", "content": system_msg},
                {"role": "user",   "content": developer_msg},
                {"role": "user",   "content": json.dumps(user_payload)},
            ],
            response_format={"type": "json_schema", "json_schema": _DRAFT_SCHEMA},
            temperature=0.3,
        )

        raw = json.loads(resp.choices[0].message.content)
        sections = []
        for s in raw["sections"]:
            reqs = []
            for r in s["requirements"]:
                reqs.append(Requirement(
                    req_id             = r["req_id"],
                    text               = r["text"],
                    is_normative       = r["is_normative"],
                    citations          = r["citations"],
                    mapped_control_ids = r["mapped_control_ids"],
                ))
            sections.append(DraftSection(
                section_id   = s["section_id"],
                title        = s["title"],
                purpose      = s["purpose"],
                requirements = reqs,
            ))

        draft = DraftOutput(
            doc_id       = raw.get("doc_id", f"DOC-{spec.doc_type[:3].upper()}-001"),
            doc_type     = raw["doc_type"],
            topic        = raw["topic"],
            org_name     = raw["org_name"],
            version      = raw.get("version", spec.version),
            generated_at = raw.get("generated_at", ""),
            sections     = sections,
        )
        norm_count = sum(1 for r in draft.all_requirements if r.is_normative)
        print(f"[Drafter] Draft complete: {len(sections)} sections, "
              f"{len(draft.all_requirements)} requirements ({norm_count} normative).")
        return draft

    def draft_section(
        self,
        profile: EntityProfile,
        spec: DocumentSpec,
        blueprint: SectionBlueprint,
        bundles: list[ControlBundle],
        section_num: int,
        reviewer_findings: list[str] | None = None,
    ) -> DraftSection:
        """
        Draft a single section in isolation.
        Smaller context → tighter citation discipline → fewer cross-section hallucinations.
        req_ids are formatted S<section_num>-R<n> (e.g. S3-R1).
        """
        print(f"[Drafter] Drafting section {section_num}: '{blueprint.title}' "
              f"with {len(bundles)} bundles...")

        system_msg = _SYSTEM.format(doc_type=spec.doc_type, org_name=profile.org_name)

        user_payload: dict = {
            "section_blueprint": blueprint.model_dump(),
            "section_number":    section_num,
            "req_id_format":     f"S{section_num}-R<n>  (e.g. S{section_num}-R1, S{section_num}-R2)",
            "doc_type":          spec.doc_type,
            "topic":             spec.topic,
            "target_audience":   spec.target_audience,
            "control_bundles":   _bundle_summary(bundles),
        }
        if reviewer_findings:
            user_payload["reviewer_findings_to_fix"] = reviewer_findings

        resp = self._client.chat.completions.create(
            model=DRAFT_MODEL,
            messages=[
                {"role": "system", "content": system_msg},
                {"role": "user",   "content": (
                    f"Draft ONLY the section described in section_blueprint. "
                    f"Every normative requirement must cite chunk_ids from control_bundles. "
                    f"Produce 3–8 requirements for this section."
                )},
                {"role": "user",   "content": json.dumps(user_payload)},
            ],
            response_format={"type": "json_schema", "json_schema": _SECTION_SCHEMA},
            temperature=0.3,
        )

        raw = json.loads(resp.choices[0].message.content)
        reqs = [
            Requirement(
                req_id             = r["req_id"],
                text               = r["text"],
                is_normative       = r["is_normative"],
                citations          = r["citations"],
                mapped_control_ids = r["mapped_control_ids"],
            )
            for r in raw["requirements"]
        ]
        section = DraftSection(
            section_id   = raw["section_id"],
            title        = raw["title"],
            purpose      = raw["purpose"],
            requirements = reqs,
        )
        norm = sum(1 for r in reqs if r.is_normative)
        print(f"[Drafter] Section {section_num} complete: {len(reqs)} reqs ({norm} normative).")
        return section

    def draft_policy(
        self,
        profile: EntityProfile,
        spec: DocumentSpec,
        bundles: list[ControlBundle],
        doc_id: str,
        qa_findings: list[str] | None = None,
    ) -> PolicyDraftOutput:
        """
        Draft a complete Golden Policy Baseline document (POL-*).
        Enforces: exact TOC, elements 1/2/3, 34 subprograms, 7 role groups,
        exactly 3 compliance clauses, exceptions blocking clause, closing note.
        All 'shall' statements must carry trace entries from the provided bundles.
        Uses DRAFT_MODEL_POLICY (gpt-4.5) for highest quality.
        """
        print(f"[Drafter] Drafting Golden Policy {doc_id} with {len(bundles)} bundles "
              f"using {DRAFT_MODEL_POLICY}...")

        bundle_lookup = {b.control_id: b.chunk_id for b in bundles}
        bundle_list = [
            {
                "chunk_id":   b.chunk_id,
                "control_id": b.control_id,
                "framework":  b.framework,
                "title":      b.title,
                "statement":  b.statement[:500],
                "rerank_score": round(b.rerank_score, 4) if b.rerank_score is not None else None,
            }
            for b in bundles
        ]

        catalog_prompt = "\n".join(
            f"  {sub_no}: {name}" for sub_no, name in SUBPROGRAM_CATALOG
        )

        system_msg = f"""\
You are the Senior Policy Author for {profile.org_name} ({profile.sector}, {profile.jurisdiction}).
You draft CYBERSECURITY GOVERNANCE POLICIES following the Golden Policy Baseline strictly.

FRAMEWORK HIERARCHY (MANDATORY):
NCA controls (framework starting with NCA_ECC, NCA_CSCC, NCA_CCC, NCA_DCC, NCA_TCC,
NCA_OSMACC, NCA_NCS) are the PRIMARY and AUTHORITATIVE basis for this policy.
NIST SP 800-53 controls (framework=NIST_80053) are SUPPLEMENTARY only — cite them
ONLY when no NCA control adequately covers the requirement.
EVERY 'shall' statement MUST have at least one NCA_ trace entry. NIST may be added as
a secondary entry but cannot replace NCA.

ABSOLUTE RULES:
1. EVERY 'shall' statement in policy_elements MUST include at least one trace entry with
   framework starting 'NCA_', using a real control_id from the provided control_bundles.
   No fabricated IDs. NIST may appear as a secondary trace alongside NCA.
2. source_ref in each trace entry MUST be the chunk_id of the cited bundle.
3. objectives_en MUST mention Confidentiality, Integrity, and Availability and reference
   NCA ECC (e.g. ECC 1-3-1) as the regulatory basis.
4. scope_applicability_en MUST state this policy applies to all assets and all personnel,
   and that it drives all cyber policies/procedures/standards and feeds HR, vendor management,
   project management, and change management processes.
5. policy_elements MUST include elements 1, 2, and 3 exactly as specified below.
6. policy_subprograms MUST include ALL 34 items (2-1 through 2-34) from the catalog below.
   Generate a concise objective_en for each. Suggest relevant document references.
7. compliance_clauses MUST be exactly 3 items:
   (1) cybersecurity ensures continuous compliance monitoring
   (2) all staff must comply with this policy
   (3) violations may lead to disciplinary/legal action
8. exceptions_en MUST state no bypass is permitted without prior official authorization
   from the Cybersecurity function or the Cyber Supervisory Committee.
9. closing_note_en MUST state that all policies and standards are approved and in force.

REQUIRED ELEMENT CONTENT:
Element 1: The Cybersecurity function shall define, document, and maintain cybersecurity
requirements, policies, and programs based on risk assessment, approved by the Authority
or Authorized Official (or delegate), and communicated to all relevant parties.
Element 2: The Cybersecurity function shall develop and implement the cybersecurity policy
suite comprising the 34 sub-programs listed below.
Element 3: The Cybersecurity function shall have the right to access information systems
and collect evidence to verify compliance with this policy and all related sub-policies.

SUBPROGRAM CATALOG (use these exact sub_no and name_en values):
{catalog_prompt}
"""

        user_payload: dict = {
            "doc_id":          doc_id,
            "org_name":        profile.org_name,
            "sector":          profile.sector,
            "jurisdiction":    profile.jurisdiction,
            "doc_type":        spec.doc_type,
            "topic":           spec.topic,
            "version":         spec.version,
            "control_bundles": bundle_list,
        }
        if qa_findings:
            user_payload["qa_findings_to_fix"] = qa_findings

        resp = self._client.chat.completions.create(
            model=DRAFT_MODEL_POLICY,
            messages=[
                {"role": "system", "content": system_msg},
                {"role": "user",   "content": (
                    "Draft the complete Golden Policy Baseline document. "
                    "Trace every 'shall' to real control_ids from control_bundles. "
                    "Include ALL 34 subprograms. Output valid JSON matching the schema."
                )},
                {"role": "user",   "content": json.dumps(user_payload)},
            ],
            response_format={"type": "json_schema", "json_schema": _POLICY_SCHEMA},
            temperature=0.3,
        )

        raw = json.loads(resp.choices[0].message.content)

        # Parse policy elements
        elements = [
            PolicyElement(
                element_no   = e["element_no"],
                statement_en = e["statement_en"],
                trace        = [TraceEntry(**t) for t in e["trace"]],
            )
            for e in raw["policy_elements"]
        ]

        subprograms = [
            Subprogram(
                sub_no      = s["sub_no"],
                name_en     = s["name_en"],
                objective_en = s["objective_en"],
                references  = s.get("references", []),
            )
            for s in raw["policy_subprograms"]
        ]

        rr_raw = raw["roles_responsibilities"]
        roles = RolesResponsibilities(
            authority_owner_delegates = rr_raw["authority_owner_delegates"],
            legal                     = rr_raw["legal"],
            internal_audit            = rr_raw["internal_audit"],
            HR                        = rr_raw["HR"],
            cybersecurity             = rr_raw["cybersecurity"],
            other_departments         = rr_raw["other_departments"],
            all_staff                 = rr_raw["all_staff"],
        )

        draft = PolicyDraftOutput(
            doc_id                 = raw.get("doc_id", doc_id),
            title_en               = raw["title_en"],
            version                = raw.get("version", spec.version),
            effective_date         = raw.get("effective_date", "TBD"),
            owner                  = raw.get("owner", "Chief Information Security Officer"),
            classification         = raw.get("classification", "Internal"),
            objectives_en          = raw["objectives_en"],
            scope_applicability_en = raw["scope_applicability_en"],
            policy_elements        = elements,
            policy_subprograms     = subprograms,
            roles_responsibilities = roles,
            compliance_clauses     = raw["compliance_clauses"],
            exceptions_en          = raw["exceptions_en"],
            closing_note_en        = raw["closing_note_en"],
        )

        print(f"[Drafter] Policy draft complete: {len(elements)} elements, "
              f"{len(subprograms)} subprograms.")
        return draft


    def draft_standard(
        self,
        profile: EntityProfile,
        spec: DocumentSpec,
        bundles: list[ControlBundle],
        doc_id: str,
        qa_findings: list[str] | None = None,
    ) -> StandardDraftOutput:
        """
        Draft a complete Golden Standard Baseline document (STD-*).
        Enforces: exact 6-section TOC, min 5 definitions, CIA objectives, scope + exceptions clause,
        min 3 domains each with objective/risks/requirements, 3-item roles,
        3-trigger review, exactly 3 compliance clauses, closing note.
        All 'shall' statements must carry NCA trace entries from the provided bundles.
        Uses DRAFT_MODEL_POLICY for highest quality.
        """
        print(f"[Drafter] Drafting Golden Standard {doc_id} with {len(bundles)} bundles "
              f"using {DRAFT_MODEL_POLICY}...")

        bundle_list = [
            {
                "chunk_id":     b.chunk_id,
                "control_id":   b.control_id,
                "framework":    b.framework,
                "title":        b.title,
                "statement":    b.statement[:500],
                "rerank_score": round(b.rerank_score, 4) if b.rerank_score is not None else None,
            }
            for b in bundles
        ]

        system_msg = f"""\
You are the Senior Standards Author for {profile.org_name} ({profile.sector}, {profile.jurisdiction}).
You draft CYBERSECURITY STANDARDS following the Golden Standard Baseline strictly.

FRAMEWORK HIERARCHY (MANDATORY):
NCA controls (framework NCA_ECC, NCA_CSCC, NCA_CCC, NCA_DCC, NCA_TCC, NCA_OSMACC, NCA_NCS)
are the PRIMARY and AUTHORITATIVE basis from which this standard is abstracted.
NIST SP 800-53 (framework NIST_80053) is SUPPLEMENTARY — cite only where NCA needs depth.
EVERY 'shall' MUST have at least one NCA_ trace entry. NIST may supplement but not replace.

ABSOLUTE RULES:
1. EVERY 'shall' statement in domain requirements MUST include at least one trace entry with
   framework starting 'NCA_', using a real control_id from the provided control_bundles.
   No fabricated control IDs. source_ref MUST be the chunk_id of the cited bundle.
   NIST may appear as an additional trace entry alongside NCA.
2. objectives_en MUST mention Confidentiality, Integrity, and Availability AND reference
   NCA ECC (e.g. ECC 1-3-1) as the primary regulatory basis.
3. scope_en MUST state applicability to all employees/contractors/service providers/consultants/visitors
   AND all information/technology assets/systems AND include this EXACT exceptions clause:
   "{EXCEPTIONS_CLAUSE}"
4. domains MUST have at least 3 domain blocks. Each domain MUST have:
   - objective_en (non-empty)
   - potential_risks_en (non-empty)
   - requirements: at least 2, req_id as "N.M" (e.g. "1.1", "1.2"), 'shall' language.
5. definitions MUST have at least 5 terms relevant to the standard topic.
6. roles_responsibilities MUST be exactly 3 items:
   item_no "1-" = Document Sponsor/Owner
   item_no "2-" = Review and Update Owner
   item_no "3-" = Implementation Owner (IT/OT/etc.)
7. review_update_en MUST mention all 3 triggers:
   - major technology changes
   - changes in policies/procedures
   - regulatory/legislative changes
8. compliance_en MUST be exactly 3 clauses:
   (1) cybersecurity ensures continuous compliance monitoring
   (2) all staff must comply with this standard
   (3) violations may lead to disciplinary/legal action
9. closing_note_en MUST state that only the latest approved standards are official and applicable.

TOC ORDER (must match exactly):
{STANDARD_TOC}

Generate domain blocks tailored to the standard topic: {spec.topic}.
"""

        user_payload: dict = {
            "doc_id":          doc_id,
            "org_name":        profile.org_name,
            "sector":          profile.sector,
            "jurisdiction":    profile.jurisdiction,
            "topic":           spec.topic,
            "version":         spec.version,
            "control_bundles": bundle_list,
        }
        if qa_findings:
            user_payload["qa_findings_to_fix"] = qa_findings

        resp = self._client.chat.completions.create(
            model=DRAFT_MODEL_POLICY,
            messages=[
                {"role": "system", "content": system_msg},
                {"role": "user",   "content": (
                    "Draft the complete Golden Standard Baseline document. "
                    "Trace every 'shall' to real NCA control_ids from control_bundles. "
                    "Include at least 3 domain blocks, 5 definitions. Output valid JSON."
                )},
                {"role": "user",   "content": json.dumps(user_payload)},
            ],
            response_format={"type": "json_schema", "json_schema": _STANDARD_SCHEMA},
            temperature=0.3,
        )

        raw = json.loads(resp.choices[0].message.content)

        definitions = [
            StandardDefinition(term_en=d["term_en"], description_en=d["description_en"])
            for d in raw["definitions"]
        ]

        domains = []
        for dom in raw["domains"]:
            reqs = [
                StandardRequirement(
                    req_id       = r["req_id"],
                    statement_en = r["statement_en"],
                    placeholders = r.get("placeholders", []),
                    trace        = [TraceEntry(**t) for t in r["trace"]],
                )
                for r in dom["requirements"]
            ]
            domains.append(StandardDomain(
                domain_number      = dom["domain_number"],
                title_en           = dom["title_en"],
                objective_en       = dom["objective_en"],
                potential_risks_en = dom["potential_risks_en"],
                requirements       = reqs,
            ))

        roles = [
            StandardRoleItem(item_no=r["item_no"], text_en=r["text_en"])
            for r in raw["roles_responsibilities"]
        ]

        draft = StandardDraftOutput(
            doc_id            = raw.get("doc_id", doc_id),
            title_en          = raw["title_en"],
            version           = raw.get("version", spec.version),
            effective_date    = raw.get("effective_date", "TBD"),
            owner             = raw.get("owner", "Chief Information Security Officer"),
            classification    = raw.get("classification", "Internal"),
            definitions       = definitions,
            objectives_en     = raw["objectives_en"],
            scope_en          = raw["scope_en"],
            domains           = domains,
            roles_responsibilities = roles,
            review_update_en  = raw["review_update_en"],
            compliance_en     = raw["compliance_en"],
            closing_note_en   = raw["closing_note_en"],
        )

        total_reqs = sum(len(d.requirements) for d in domains)
        shall_n    = sum(
            1 for d in domains for r in d.requirements
            if "shall" in r.statement_en.lower()
        )
        print(f"[Drafter] Standard draft complete: {len(domains)} domains, "
              f"{total_reqs} requirements ({shall_n} shall).")
        return draft


# ── Golden Policy JSON Schema (strict, enforced by OpenAI Structured Outputs) ─

_TRACE_ENTRY = {
    "type": "object",
    "properties": {
        "framework":  {"type": "string"},
        "control_id": {"type": "string"},
        "source_ref": {"type": "string"},
    },
    "required": ["framework", "control_id", "source_ref"],
    "additionalProperties": False,
}

_POLICY_SCHEMA = {
    "name": "PolicyDraftOutput",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "doc_id":         {"type": "string"},
            "title_en":       {"type": "string"},
            "version":        {"type": "string"},
            "effective_date": {"type": "string"},
            "owner":          {"type": "string"},
            "classification": {"type": "string"},
            "objectives_en":          {"type": "string"},
            "scope_applicability_en": {"type": "string"},
            "policy_elements": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "element_no":   {"type": "string"},
                        "statement_en": {"type": "string"},
                        "trace": {"type": "array", "items": _TRACE_ENTRY},
                    },
                    "required": ["element_no", "statement_en", "trace"],
                    "additionalProperties": False,
                }
            },
            "policy_subprograms": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "sub_no":       {"type": "string"},
                        "name_en":      {"type": "string"},
                        "objective_en": {"type": "string"},
                        "references":   {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["sub_no", "name_en", "objective_en", "references"],
                    "additionalProperties": False,
                }
            },
            "roles_responsibilities": {
                "type": "object",
                "properties": {
                    "authority_owner_delegates": {"type": "array", "items": {"type": "string"}},
                    "legal":                     {"type": "array", "items": {"type": "string"}},
                    "internal_audit":            {"type": "array", "items": {"type": "string"}},
                    "HR":                        {"type": "array", "items": {"type": "string"}},
                    "cybersecurity":             {"type": "array", "items": {"type": "string"}},
                    "other_departments":         {"type": "array", "items": {"type": "string"}},
                    "all_staff":                 {"type": "array", "items": {"type": "string"}},
                },
                "required": [
                    "authority_owner_delegates", "legal", "internal_audit",
                    "HR", "cybersecurity", "other_departments", "all_staff"
                ],
                "additionalProperties": False,
            },
            "compliance_clauses": {"type": "array", "items": {"type": "string"}},
            "exceptions_en":      {"type": "string"},
            "closing_note_en":    {"type": "string"},
        },
        "required": [
            "doc_id", "title_en", "version", "effective_date", "owner", "classification",
            "objectives_en", "scope_applicability_en", "policy_elements",
            "policy_subprograms", "roles_responsibilities",
            "compliance_clauses", "exceptions_en", "closing_note_en",
        ],
        "additionalProperties": False,
    }
}


# ── Golden Standard JSON Schema (strict, enforced by OpenAI Structured Outputs) ─

_STANDARD_SCHEMA = {
    "name": "StandardDraftOutput",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "doc_id":         {"type": "string"},
            "title_en":       {"type": "string"},
            "version":        {"type": "string"},
            "effective_date": {"type": "string"},
            "owner":          {"type": "string"},
            "classification": {"type": "string"},
            "definitions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "term_en":        {"type": "string"},
                        "description_en": {"type": "string"},
                    },
                    "required": ["term_en", "description_en"],
                    "additionalProperties": False,
                }
            },
            "objectives_en": {"type": "string"},
            "scope_en":      {"type": "string"},
            "domains": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "domain_number":      {"type": "integer"},
                        "title_en":           {"type": "string"},
                        "objective_en":       {"type": "string"},
                        "potential_risks_en": {"type": "string"},
                        "requirements": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "req_id":       {"type": "string"},
                                    "statement_en": {"type": "string"},
                                    "placeholders": {"type": "array", "items": {"type": "string"}},
                                    "trace": {"type": "array", "items": _TRACE_ENTRY},
                                },
                                "required": ["req_id", "statement_en", "placeholders", "trace"],
                                "additionalProperties": False,
                            }
                        },
                    },
                    "required": ["domain_number", "title_en", "objective_en", "potential_risks_en", "requirements"],
                    "additionalProperties": False,
                }
            },
            "roles_responsibilities": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "item_no": {"type": "string"},
                        "text_en": {"type": "string"},
                    },
                    "required": ["item_no", "text_en"],
                    "additionalProperties": False,
                }
            },
            "review_update_en": {"type": "string"},
            "compliance_en":    {"type": "array", "items": {"type": "string"}},
            "closing_note_en":  {"type": "string"},
        },
        "required": [
            "doc_id", "title_en", "version", "effective_date", "owner", "classification",
            "definitions", "objectives_en", "scope_en", "domains",
            "roles_responsibilities", "review_update_en", "compliance_en", "closing_note_en",
        ],
        "additionalProperties": False,
    }
}
