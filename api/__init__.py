"""RepoSage FastAPI Application Package.

Purpose:
    Exposes HTTP endpoints for cited RAG/agent querying (`/v1/ask`), human-in-the-loop
    draft creation and approval (`/v1/drafts`, `/v1/approvals/{id}`), user feedback
    (`/v1/feedback`), tenant-scoped execution traces (`/v1/traces/{id}`), evaluation
    run summaries (`/v1/eval/runs`), and liveness checks (`/healthz`).
"""
