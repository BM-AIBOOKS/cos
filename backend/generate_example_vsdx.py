"""
generate_example_vsdx.py — standalone script to test the Visio diagram pipeline.

Builds a realistic Vulnerability Management ProcedureDraftOutput, runs
DiagramGenerator.generate_swimlane_vsdx() and generate_flowchart_vsdx(),
converts to PNG via LibreOffice, and saves:

    example_swimlane.vsdx
    example_swimlane.png   (if LibreOffice available)
    example_flowchart.vsdx
    example_flowchart.png  (if LibreOffice available)

Usage:
    cd backend
    python generate_example_vsdx.py
"""
from __future__ import annotations

import json
import os
import sys

# ── Make sure the backend package is importable ────────────────────────────────
sys.path.insert(0, os.path.dirname(__file__))

from app.policy_factory.models import (
    ProcedureDraftOutput,
    ProcedurePhase,
    ProcedureStep,
    ProcedureRoleItem,
    ProcedureVerificationCheck,
)


# ══════════════════════════════════════════════════════════════════════════════
# Build a realistic Vulnerability Management procedure draft
# ══════════════════════════════════════════════════════════════════════════════

def build_vuln_mgmt_draft() -> ProcedureDraftOutput:
    roles = [
        ProcedureRoleItem(role_title="Vulnerability Manager",      responsibilities=["Own the vulnerability management lifecycle"]),
        ProcedureRoleItem(role_title="Security Analyst",           responsibilities=["Run scans, analyse findings, assign severity"]),
        ProcedureRoleItem(role_title="System Owner",               responsibilities=["Approve and oversee patching on owned systems"]),
        ProcedureRoleItem(role_title="Patch Engineer",             responsibilities=["Deploy patches and validate remediation"]),
        ProcedureRoleItem(role_title="CISO",                       responsibilities=["Approve risk-acceptance for critical findings"]),
    ]

    phases = [
        ProcedurePhase(
            phase_name="Preparation",
            phase_intro="Establish scanning scope, credentials, and asset inventory before initiating vulnerability discovery.",
            steps=[
                ProcedureStep(
                    step_no="1",
                    phase="Preparation",
                    actor="Vulnerability Manager",
                    action="Define scanning scope: confirm asset inventory is current and all IP ranges, cloud accounts, and OT segments are included.",
                    expected_output="Approved scanning scope document.",
                    code_block="",
                    citations=["NCA-ECC-2.1"],
                ),
                ProcedureStep(
                    step_no="2",
                    phase="Preparation",
                    actor="Security Analyst",
                    action="Configure scanner credentials and verify authenticated access to all target systems using least-privilege service accounts.",
                    expected_output="Scanner credential validation report — 0 authentication failures.",
                    code_block="nessus-cli scan --policy authenticated --targets scope.txt",
                    citations=["NCA-ECC-3.2"],
                ),
                ProcedureStep(
                    step_no="3",
                    phase="Preparation",
                    actor="Security Analyst",
                    action="Review and approve scan policy configuration — confirm plugin families, safe checks enabled, and scan window set to off-peak hours.",
                    expected_output="Approved scan policy configuration.",
                    code_block="",
                    citations=["NCA-ECC-3.2"],
                ),
            ],
        ),
        ProcedurePhase(
            phase_name="Discovery & Scanning",
            phase_intro="Execute authenticated vulnerability scans across all in-scope assets and collect raw findings.",
            steps=[
                ProcedureStep(
                    step_no="4",
                    phase="Discovery & Scanning",
                    actor="Security Analyst",
                    action="Launch authenticated vulnerability scan across all in-scope hosts. Monitor progress and address any scan errors in real time.",
                    expected_output="Completed scan with < 5% unreachable hosts.",
                    code_block="nessus-cli scan launch --scan-id 1001 --wait",
                    citations=["NCA-ECC-3.3"],
                ),
                ProcedureStep(
                    step_no="5",
                    phase="Discovery & Scanning",
                    actor="Security Analyst",
                    action="Export raw findings in CSV and NESSUS formats; upload to vulnerability management platform.",
                    expected_output="Findings uploaded to VM platform; record count matches scanner output.",
                    code_block="nessus-cli export --format csv --output findings.csv",
                    citations=["NCA-ECC-3.3"],
                ),
            ],
        ),
        ProcedurePhase(
            phase_name="Analysis & Prioritisation",
            phase_intro="Triage findings by severity, asset criticality, and exploitability to determine remediation priority.",
            steps=[
                ProcedureStep(
                    step_no="6",
                    phase="Analysis & Prioritisation",
                    actor="Security Analyst",
                    action="De-duplicate findings and validate CVSS scores against NVD. Adjust severity for asset criticality using the risk rating matrix.",
                    expected_output="Normalised vulnerability register with adjusted risk ratings.",
                    code_block="",
                    citations=["NCA-ECC-3.4"],
                ),
                ProcedureStep(
                    step_no="7",
                    phase="Analysis & Prioritisation",
                    actor="Security Analyst",
                    action="Check CVEs against CISA KEV list and internal threat intelligence feeds. Flag actively exploited vulnerabilities as Critical-Priority.",
                    expected_output="Critical-priority flag applied to KEV-listed CVEs.",
                    code_block="python check_kev.py --input findings.csv --output kev_flagged.csv",
                    citations=["NCA-ECC-3.4"],
                ),
                ProcedureStep(
                    step_no="8",
                    phase="Analysis & Prioritisation",
                    actor="Vulnerability Manager",
                    action="Review and approve prioritised vulnerability register. Assign each finding to the responsible System Owner for acknowledgement.",
                    expected_output="Signed-off vulnerability register; notifications sent to System Owners.",
                    code_block="",
                    citations=["NCA-ECC-3.4"],
                ),
            ],
        ),
        ProcedurePhase(
            phase_name="Remediation & Patching",
            phase_intro="System Owners and Patch Engineers remediate findings within mandatory SLA windows.",
            steps=[
                ProcedureStep(
                    step_no="9",
                    phase="Remediation & Patching",
                    actor="System Owner",
                    action="Acknowledge assigned findings and confirm remediation plan within 48 hours of assignment. Escalate to CISO if SLA compliance is not achievable.",
                    expected_output="Acknowledgement and remediation plan recorded in VM platform.",
                    code_block="",
                    citations=["NCA-ECC-3.5"],
                ),
                ProcedureStep(
                    step_no="10",
                    phase="Remediation & Patching",
                    actor="Patch Engineer",
                    action="Deploy patches in the test environment first. Validate no service degradation before promoting to production. Follow the Change Management procedure.",
                    expected_output="Patch deployed in test; change ticket approved for production.",
                    code_block="ansible-playbook patch_deploy.yml --limit test_env --check",
                    citations=["NCA-ECC-3.5"],
                ),
                ProcedureStep(
                    step_no="11",
                    phase="Remediation & Patching",
                    actor="Patch Engineer",
                    action="Deploy patch to production systems within the approved change window. Document rollback procedure before execution.",
                    expected_output="Patch deployed to production; rollback plan documented.",
                    code_block="ansible-playbook patch_deploy.yml --limit prod_env",
                    citations=["NCA-ECC-3.5"],
                ),
                ProcedureStep(
                    step_no="12",
                    phase="Remediation & Patching",
                    actor="System Owner",
                    action="Verify patch application and validate system functionality post-deployment. Confirm system availability metrics are within SLA.",
                    expected_output="Post-patch validation report; system health confirmed.",
                    code_block="",
                    citations=["NCA-ECC-3.5"],
                ),
            ],
        ),
        ProcedurePhase(
            phase_name="Verification & Closure",
            phase_intro="Re-scan to confirm remediation, accept residual risk where applicable, and close findings.",
            steps=[
                ProcedureStep(
                    step_no="13",
                    phase="Verification & Closure",
                    actor="Security Analyst",
                    action="Execute targeted re-scan of remediated assets to verify patch effectiveness. Compare against baseline findings.",
                    expected_output="Re-scan report showing zero recurrence of remediated CVEs.",
                    code_block="nessus-cli scan launch --scan-id 1002 --targets remediated.txt --wait",
                    citations=["NCA-ECC-3.6"],
                ),
                ProcedureStep(
                    step_no="14",
                    phase="Verification & Closure",
                    actor="Vulnerability Manager",
                    action="Review re-scan results. Close remediated findings in the VM platform. For unresolved items, assess residual risk and determine acceptance or escalation.",
                    expected_output="Closed findings updated in VM platform; residual risk items logged.",
                    code_block="",
                    citations=["NCA-ECC-3.6"],
                ),
                ProcedureStep(
                    step_no="15",
                    phase="Verification & Closure",
                    actor="CISO",
                    action="Approve risk acceptance for any findings that cannot be remediated within SLA due to operational constraints. Sign off formal exception record.",
                    expected_output="Signed exception record with compensating controls and review date.",
                    code_block="",
                    citations=["NCA-ECC-3.6"],
                ),
            ],
        ),
    ]

    return ProcedureDraftOutput(
        doc_id="PRC-VM-01",
        title_en="Vulnerability Management Procedure",
        version="1.0",
        effective_date="2025-01-01",
        owner="Chief Information Security Officer",
        classification="Confidential",
        parent_policy_id="POL-CS-01",
        parent_standard_id="STD-VM-01",
        objective_en=(
            "This procedure governs the identification, classification, prioritisation, "
            "remediation, and verification of vulnerabilities across all information assets "
            "in scope, in accordance with NCA ECC requirements."
        ),
        scope_en=(
            "Applies to all IT systems, cloud workloads, OT/SCADA segments, and third-party "
            "managed assets within the organisation's defined scope."
        ),
        roles_responsibilities=roles,
        prerequisites=[
            "Asset inventory is current and approved.",
            "Scanner credentials are provisioned and tested.",
            "Change management process is in place for production patching.",
        ],
        tools_required=[
            "Tenable Nessus Professional (v10.x)",
            "Ansible Automation Platform (v2.4)",
            "CISA KEV feed (daily pull)",
        ],
        phases=phases,
        decision_points_and_escalations=(
            "If a Critical finding cannot be remediated within 7 days, escalate to CISO for "
            "risk-acceptance decision. If re-scan fails to confirm remediation, re-enter the "
            "Remediation phase and notify the System Owner."
        ),
        exception_handling_en=(
            "Exceptions require CISO written approval and compensating controls documented "
            "within 48 hours of exception request."
        ),
        verification_checks=[
            ProcedureVerificationCheck(
                check_id="V1",
                description="Authenticated scan coverage ≥ 95% of in-scope hosts.",
                method="automated",
                expected_result="Scanner report shows < 5% unreachable hosts.",
                evidence_artifact="Scan coverage report",
            ),
            ProcedureVerificationCheck(
                check_id="V2",
                description="Critical findings remediated within 7-day SLA.",
                method="audit review",
                expected_result="Zero overdue critical findings in VM platform.",
                evidence_artifact="Vulnerability register aging report",
            ),
            ProcedureVerificationCheck(
                check_id="V3",
                description="Re-scan confirms zero recurrence of closed findings.",
                method="automated",
                expected_result="Re-scan report with 0 recurrences.",
                evidence_artifact="Re-scan validation report",
            ),
        ],
        evidence_collection=[
            "Scan reports (raw + normalised)",
            "Remediation evidence screenshots / change tickets",
        ],
        swimlane_diagram="",
    )


# ══════════════════════════════════════════════════════════════════════════════
# Run the Visio pipeline
# ══════════════════════════════════════════════════════════════════════════════

def main() -> None:
    out_dir = os.path.dirname(__file__)
    draft   = build_vuln_mgmt_draft()

    print(f"\n{'='*60}")
    print(f"  Procedure : {draft.title_en}")
    print(f"  Doc ID    : {draft.doc_id}")
    print(f"  Phases    : {len(draft.phases)}")
    print(f"  Roles     : {len(draft.roles_responsibilities)}")
    total_steps = sum(len(ph.steps) for ph in draft.phases)
    print(f"  Steps     : {total_steps}")
    print(f"{'='*60}\n")

    from app.policy_factory.agents.diagram_generator import DiagramGenerator
    from app.policy_factory.agents.renderer_visio import vsdx_to_png

    gen = DiagramGenerator()

    # ── JSON specs ─────────────────────────────────────────────────────────────
    print("Generating diagram JSON specs…")
    json_specs = gen.generate_diagram_json(draft)
    for i, js in enumerate(json_specs):
        path = os.path.join(out_dir, f"example_swimlane_spec_{i+1}.json")
        with open(path, "w", encoding="utf-8") as f:
            f.write(js)
        print(f"  → {path}")

    # ── Swimlane VSDX ──────────────────────────────────────────────────────────
    print("\nGenerating swimlane VSDX…")
    vsdx_list = gen.generate_swimlane_vsdx(draft)
    if not vsdx_list:
        print("  ERROR: generate_swimlane_vsdx returned empty list.")
    for i, vsdx_bytes in enumerate(vsdx_list):
        # Save VSDX
        suffix = f"_{i+1}" if len(vsdx_list) > 1 else ""
        vsdx_path = os.path.join(out_dir, f"example_swimlane{suffix}.vsdx")
        with open(vsdx_path, "wb") as f:
            f.write(vsdx_bytes)
        print(f"  VSDX → {vsdx_path}  ({len(vsdx_bytes):,} bytes)")

        # Convert to PNG via LibreOffice
        print(f"  Converting to PNG via LibreOffice…")
        png = vsdx_to_png(vsdx_bytes)
        if png:
            png_path = os.path.join(out_dir, f"example_swimlane{suffix}.png")
            with open(png_path, "wb") as f:
                f.write(png)
            print(f"  PNG  → {png_path}  ({len(png):,} bytes)")
        else:
            print("  LibreOffice not available — falling back to matplotlib PNG…")
            png_list = gen.generate_swimlane(draft)
            for j, mpl_png in enumerate(png_list):
                mpl_path = os.path.join(out_dir, f"example_swimlane_mpl_{j+1}.png")
                with open(mpl_path, "wb") as f:
                    f.write(mpl_png)
                print(f"  PNG  → {mpl_path}  ({len(mpl_png):,} bytes)  [matplotlib]")

    # ── Flowchart VSDX ─────────────────────────────────────────────────────────
    print("\nGenerating flowchart VSDX…")
    fc_vsdx_list = gen.generate_flowchart_vsdx(draft)
    if not fc_vsdx_list:
        print("  ERROR: generate_flowchart_vsdx returned empty list.")
    for i, vsdx_fc in enumerate(fc_vsdx_list):
        suffix = f"_{i+1}" if len(fc_vsdx_list) > 1 else ""
        fc_path = os.path.join(out_dir, f"example_flowchart{suffix}.vsdx")
        with open(fc_path, "wb") as f:
            f.write(vsdx_fc)
        print(f"  VSDX → {fc_path}  ({len(vsdx_fc):,} bytes)")

        print(f"  Converting to PNG via LibreOffice…")
        png_fc = vsdx_to_png(vsdx_fc)
        if png_fc:
            png_fc_path = os.path.join(out_dir, f"example_flowchart{suffix}.png")
            with open(png_fc_path, "wb") as f:
                f.write(png_fc)
            print(f"  PNG  → {png_fc_path}  ({len(png_fc):,} bytes)")
        else:
            print("  LibreOffice not available — falling back to matplotlib PNG…")
            fc_mpl_list = gen.generate_flowchart_png(draft)
            for j, mpl_fc in enumerate(fc_mpl_list):
                mpl_fc_path = os.path.join(out_dir, f"example_flowchart_mpl_{j+1}.png")
                with open(mpl_fc_path, "wb") as f:
                    f.write(mpl_fc)
                print(f"  PNG  → {mpl_fc_path}  ({len(mpl_fc):,} bytes)  [matplotlib]")

    print(f"\n{'='*60}")
    print("  Done. Files written to:", out_dir)
    print(f"{'='*60}\n")


if __name__ == "__main__":
    main()
