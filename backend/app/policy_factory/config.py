import os
from pathlib import Path

try:
    from dotenv import load_dotenv as _load_dotenv
    _HAS_DOTENV = True
except ImportError:
    _HAS_DOTENV = False

# Base directory resolves to backend/ root (parent.parent.parent of this file)
# File is at: backend/app/policy_factory/config.py
# So: parent = policy_factory/, parent.parent = app/, parent.parent.parent = backend/
_THIS_FILE = Path(__file__).resolve()
BASE_DIR = str(_THIS_FILE.parent.parent.parent)   # backend/  (or /app/ in Docker)

# Load .env from backend root so secrets are available regardless of how the
# process is launched (uvicorn, pytest, run scripts, etc.)
_env_path = Path(BASE_DIR) / ".env"
if _env_path.exists():
    if _HAS_DOTENV:
        _load_dotenv(_env_path, override=True)
    else:
        for _line in _env_path.read_text(encoding="utf-8").splitlines():
            _line = _line.strip()
            if _line and not _line.startswith("#") and "=" in _line:
                _k, _v = _line.split("=", 1)
                os.environ[_k.strip()] = _v.strip()

# NOTE: Secrets must not be checked into version control.
#       Provide values via environment variables or a secrets manager.
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY")
HF_TOKEN = os.environ.get("HF_TOKEN")

NIST_JSON        = os.path.join(BASE_DIR, "NIST3.json")    # NIST with uae_ia_id + nca_id
UAE_JSON         = os.path.join(BASE_DIR, "uae.json")
NCA_JSON         = os.path.join(BASE_DIR, "nca_oscal_catalog.json")
NIST_VECS_CACHE  = os.path.join(BASE_DIR, "oai_nist_vecs.pkl")
UAE_VECS_CACHE   = os.path.join(BASE_DIR, "oai_uae_vecs.pkl")
NCA_VECS_CACHE   = os.path.join(BASE_DIR, "oai_nca_vecs.pkl")
OUTPUT_DIR       = os.path.join(BASE_DIR, "policy_output")

EMBED_MODEL           = "text-embedding-3-large"
PLAN_MODEL            = "o3"              # planner — reasoning model
DRAFT_MODEL           = "gpt-4o"          # drafter + editor (generic doc types)
DRAFT_MODEL_POLICY    = "gpt-4o"          # Golden Policy Baseline drafter
ENRICH_MODEL          = "gpt-4o-mini"     # enricher (cost-efficient, bounded task)

RETRIEVAL_TOP_K_PER_QUERY = 30   # dense retrieval per query before reranking
RERANK_TOP_K              = 20   # chunks kept per section after cross-encoder reranking
MAX_DRAFT_RETRIES         = 2    # per-section re-draft attempts if validation fails

# Cross-encoder model (sentence-transformers, downloaded on first use, ~80 MB)
RERANK_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"
