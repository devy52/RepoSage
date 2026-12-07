"""Unit tests for Approval Gate and Sandbox Write Tool (create_draft_comment).

Verifies WRITES_ENABLED kill switch, missing/rejected approval enforcement,
approver role authorization, payload hash tamper detection, sandbox repo scope,
and successful audited write execution.
"""

import pytest

from agent.tools.create_draft_comment import (
    DECISION_APPROVED,
    ApprovalRequiredError,
    CreateDraftCommentTool,
    InMemoryApprovalStore,
    PayloadTamperedError,
    SandboxScopeError,
    WritesDisabledError,
)
from agent.tools.draft_reply import compute_draft_payload_hash

SANDBOX_REPO = "user/reposage-sandbox"


def _fail_poster(_repo: str, _issue: int, _body: str) -> str:
    raise AssertionError("GitHub poster must not be called when security gate blocks write.")


def test_create_draft_comment_blocked_when_writes_disabled():
    """Verify WRITES_ENABLED=false blocks execution and logs audit event."""
    store = InMemoryApprovalStore()
    tool = CreateDraftCommentTool(
        approval_store=store,
        sandbox_repo=SANDBOX_REPO,
        writes_enabled=False,
        poster_fn=_fail_poster,
    )

    with pytest.raises(WritesDisabledError):
        tool.run(
            {
                "tool_call_id": "tc-1",
                "target_repo": SANDBOX_REPO,
                "issue_number": 5,
                "body": "Suggested fix [chunk-1].",
            }
        )

    assert store.audit_events[-1]["action"] == "write_denied_kill_switch"


def test_create_draft_comment_refused_without_approval_row():
    """Verify missing approval record refuses write."""
    store = InMemoryApprovalStore()
    tool = CreateDraftCommentTool(
        approval_store=store,
        sandbox_repo=SANDBOX_REPO,
        writes_enabled=True,
        poster_fn=_fail_poster,
    )

    with pytest.raises(ApprovalRequiredError):
        tool.run(
            {
                "tool_call_id": "tc-missing",
                "target_repo": SANDBOX_REPO,
                "issue_number": 5,
                "body": "Suggested fix [chunk-1].",
            }
        )

    assert store.audit_events[-1]["action"] == "write_denied_unapproved"


def test_create_draft_comment_refused_for_unauthorized_approver_role():
    """Verify community role approval cannot authorize external write."""
    store = InMemoryApprovalStore()
    body = "Suggested fix [chunk-1]."
    payload_hash = compute_draft_payload_hash(SANDBOX_REPO, 5, body)
    store.record_approval(
        tool_call_id="tc-comm",
        approved_by="user-comm-1",
        approver_role="community",
        decision=DECISION_APPROVED,
        approved_payload_hash=payload_hash,
    )

    tool = CreateDraftCommentTool(
        approval_store=store,
        sandbox_repo=SANDBOX_REPO,
        writes_enabled=True,
        poster_fn=_fail_poster,
    )

    with pytest.raises(ApprovalRequiredError, match="not authorized"):
        tool.run(
            {
                "tool_call_id": "tc-comm",
                "target_repo": SANDBOX_REPO,
                "issue_number": 5,
                "body": body,
            }
        )

    assert store.audit_events[-1]["action"] == "write_denied_unauthorized_role"


def test_create_draft_comment_refused_when_payload_altered_after_approval():
    """Verify altering draft body after approval fails closed with PayloadTamperedError."""
    store = InMemoryApprovalStore()
    original_body = "Approved reply citing [chunk-1]."
    approved_hash = compute_draft_payload_hash(SANDBOX_REPO, 5, original_body)
    store.record_approval(
        tool_call_id="tc-tamper",
        approved_by="user-maint-1",
        approver_role="maintainer",
        decision=DECISION_APPROVED,
        approved_payload_hash=approved_hash,
    )

    tool = CreateDraftCommentTool(
        approval_store=store,
        sandbox_repo=SANDBOX_REPO,
        writes_enabled=True,
        poster_fn=_fail_poster,
    )

    with pytest.raises(PayloadTamperedError):
        tool.run(
            {
                "tool_call_id": "tc-tamper",
                "target_repo": SANDBOX_REPO,
                "issue_number": 5,
                "body": "Tampered malicious reply!",
            }
        )

    assert store.audit_events[-1]["action"] == "write_denied_payload_tampered"


def test_create_draft_comment_refused_outside_sandbox_repo():
    """Verify target_repo outside configured sandbox is rejected."""
    store = InMemoryApprovalStore()
    tool = CreateDraftCommentTool(
        approval_store=store,
        sandbox_repo=SANDBOX_REPO,
        writes_enabled=True,
        poster_fn=_fail_poster,
    )

    with pytest.raises(SandboxScopeError):
        tool.run(
            {
                "tool_call_id": "tc-scope",
                "target_repo": "fastapi/fastapi",
                "issue_number": 5,
                "body": "Unauthorized upstream write",
            }
        )

    assert store.audit_events[-1]["action"] == "write_denied_scope"


def test_create_draft_comment_succeeds_with_valid_approval_and_matching_hash():
    """Verify valid maintainer approval and intact payload hash execute sandbox write."""
    store = InMemoryApprovalStore()
    body = "Confirmed behavior per FastAPI docs [chunk-1]."
    approved_hash = compute_draft_payload_hash(SANDBOX_REPO, 12, body)
    store.record_approval(
        tool_call_id="tc-ok",
        approved_by="user-maint-1",
        approver_role="maintainer",
        decision=DECISION_APPROVED,
        approved_payload_hash=approved_hash,
    )

    posted_calls: list[tuple[str, int, str]] = []

    def stub_poster(repo: str, issue_num: int, comment_body: str) -> str:
        posted_calls.append((repo, issue_num, comment_body))
        return f"https://github.com/{repo}/issues/{issue_num}#issuecomment-999"

    tool = CreateDraftCommentTool(
        approval_store=store,
        sandbox_repo=SANDBOX_REPO,
        writes_enabled=True,
        poster_fn=stub_poster,
    )

    output = tool.run(
        {
            "tool_call_id": "tc-ok",
            "target_repo": SANDBOX_REPO,
            "issue_number": 12,
            "body": body,
        }
    )

    assert len(posted_calls) == 1
    assert output.status == "executed"
    assert output.comment_url == f"https://github.com/{SANDBOX_REPO}/issues/12#issuecomment-999"
    assert output.payload_hash == approved_hash
    assert store.statuses["tc-ok"] == "executed"
    assert store.audit_events[-1]["action"] == "create_draft_comment_executed"
