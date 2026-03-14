"""
Policy & Standard Generator — integrated into Controls Intelligence Hub.

Routes:
  POST /api/generate          — generate a policy or standard document
  GET  /api/generate/status/{job_id} — poll generation job status
  GET  /api/generate/topics   — list available policy/standard topics
"""
import asyncio
import json
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter()

# ── In-memory job store ───────────────────────────────────────────────────────

_jobs: dict[str, dict] = {}

# ── Request / Response models ─────────────────────────────────────────────────

class EntityProfileIn(BaseModel):
    org_name: str
    sector: str = "Financial Services"
    hosting_model: str = "hybrid"
    soc_model: str = "internal"
    data_classification: list[str] = ["confidential", "restricted", "public"]
    ot_presence: bool = False
    critical_systems: list[str] = []
    jurisdiction: str = "UAE"


class GenerateRequest(BaseModel):
    doc_type: Literal["policy", "standard", "procedure"]
    topic: str
    doc_id: Optional[str] = None          # e.g. "POL-01", "STD-02" — enables Golden Baseline
    scope: str = "All information assets and cybersecurity functions"
    target_audience: str = "All staff, IT, cybersecurity teams"
    version: str = "1.0"
    profile: EntityProfileIn = EntityProfileIn(org_name="Organisation")


class GenerateResponse(BaseModel):
    job_id: str
    status: str
    message: str


# ── Predefined topic catalogue ────────────────────────────────────────────────

POLICY_TOPICS = [
    ("POL-01", "Cybersecurity Governance"),
    ("POL-06", "Incident and Threat Management"),
    ("POL-07", "Security Logging and Monitoring"),
    ("POL-08", "Cybersecurity Risk Management"),
    ("POL-09", "Identity and Access Management"),
    ("POL-12", "Cybersecurity Regulatory Compliance"),
    ("POL-14", "Third-Party Cybersecurity"),
    ("POL-16", "Cloud and Hosting Security"),
    ("POL-17", "Data Protection and Information Security"),
    ("POL-19", "Business Continuity Cybersecurity"),
    ("POL-34", "Cybersecurity Audit and Review"),
]

STANDARD_TOPICS = [
    ("STD-02", "Access Control"),
    ("STD-03", "Vulnerability Management"),
    ("STD-04", "Patch Management"),
    ("STD-05", "Cryptography"),
    ("STD-06", "Network Security"),
    ("STD-07", "Secure Configuration"),
    ("STD-08", "Incident Response"),
    ("STD-09", "Data Classification"),
    ("STD-10", "Asset Management"),
    ("STD-11", "Business Continuity"),
    ("STD-12", "Secure Development"),
    ("STD-13", "Cloud Security"),
    ("STD-14", "Email Security"),
    ("STD-15", "Physical Security"),
    ("STD-16", "Remote Access Security"),
    ("STD-17", "Mobile Device Security"),
    ("STD-18", "Third-Party Risk"),
    ("STD-19", "Awareness and Training"),
    ("STD-20", "Logging and Monitoring"),
    ("STD-21", "Backup and Recovery"),
    ("STD-22", "Penetration Testing"),
    ("STD-23", "Social Media Security"),
    ("STD-24", "Database Security"),
    ("STD-25", "Server Security"),
    ("STD-26", "Application Security"),
    ("STD-27", "Malware Protection"),
    ("STD-28", "OT/ICS Security"),
    ("STD-29", "Identity Governance"),
    ("STD-30", "Privileged Access Management"),
    ("STD-31", "Security Architecture"),
    ("STD-32", "Risk Assessment"),
]


@router.get("/generate/topics")
async def get_topics():
    return {
        "policies":  [{"doc_id": d, "topic": t} for d, t in POLICY_TOPICS],
        "standards": [{"doc_id": d, "topic": t} for d, t in STANDARD_TOPICS],
    }


# ── Background generation worker ─────────────────────────────────────────────

def _run_generation(job_id: str, req: GenerateRequest):
    """Runs the PolicyFactory pipeline synchronously in a background thread."""
    try:
        _jobs[job_id]["status"] = "running"
        _jobs[job_id]["started_at"] = datetime.now(timezone.utc).isoformat()

        from app.policy_factory.pipeline import PolicyFactory
        from app.policy_factory.models import EntityProfile, DocumentSpec
        from app.policy_factory.config import OUTPUT_DIR

        profile = EntityProfile(
            org_name=req.profile.org_name,
            sector=req.profile.sector,
            hosting_model=req.profile.hosting_model,
            soc_model=req.profile.soc_model,
            data_classification=req.profile.data_classification,
            ot_presence=req.profile.ot_presence,
            critical_systems=req.profile.critical_systems,
            jurisdiction=req.profile.jurisdiction,
        )

        spec = DocumentSpec(
            doc_type=req.doc_type,
            topic=req.topic,
            scope=req.scope,
            target_audience=req.target_audience,
            version=req.version,
        )

        # Inject doc_id onto spec so pipeline uses Golden Baseline route
        # (pipeline uses getattr(spec, "doc_id", None) — set via object __dict__)
        if req.doc_id:
            object.__setattr__(spec, "doc_id", req.doc_id)

        factory = PolicyFactory()
        result = factory.run(profile=profile, spec=spec, output_dir=OUTPUT_DIR)

        _jobs[job_id]["status"] = "completed"
        _jobs[job_id]["result"] = result
        _jobs[job_id]["completed_at"] = datetime.now(timezone.utc).isoformat()

    except Exception as exc:
        _jobs[job_id]["status"] = "failed"
        _jobs[job_id]["error"] = str(exc)
        _jobs[job_id]["completed_at"] = datetime.now(timezone.utc).isoformat()
        import traceback
        _jobs[job_id]["traceback"] = traceback.format_exc()


@router.post("/generate", response_model=GenerateResponse)
async def generate_document(req: GenerateRequest):
    job_id = str(uuid.uuid4())[:8]
    _jobs[job_id] = {
        "job_id":      job_id,
        "status":      "queued",
        "doc_type":    req.doc_type,
        "topic":       req.topic,
        "doc_id":      req.doc_id,
        "org_name":    req.profile.org_name,
        "queued_at":   datetime.now(timezone.utc).isoformat(),
        "result":      None,
        "error":       None,
    }

    # Run in a background thread (CPU-bound generation)
    thread = threading.Thread(target=_run_generation, args=(job_id, req), daemon=True)
    thread.start()

    return GenerateResponse(
        job_id=job_id,
        status="queued",
        message=f"Generation started for {req.doc_type}: {req.topic}",
    )


@router.get("/generate/status/{job_id}")
async def get_job_status(job_id: str):
    job = _jobs.get(job_id)
    if not job:
        raise HTTPException(404, f"Job {job_id} not found")
    return job


@router.get("/generate/jobs")
async def list_jobs():
    """List all generation jobs (most recent first)."""
    jobs = sorted(_jobs.values(), key=lambda j: j.get("queued_at", ""), reverse=True)
    return {"jobs": jobs, "total": len(jobs)}
