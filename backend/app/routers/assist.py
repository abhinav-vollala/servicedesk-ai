"""Agent Assist endpoints. Staff only. Every endpoint first applies the SAME ticket-visibility rule
as the ticket API (agents: assigned + unassigned; admins: all), so assist can never be used to read
a ticket the caller could not open. Invisible tickets return 404."""
import json
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.ai import assist
from app.ai.generation import NO_ANSWER_TEXT
from app.database import get_db
from app.deps import get_stack, require_roles
from app.enums import Role, Status, SuggestionStatus
from app.models import AiSuggestion, Ticket, TicketComment, User
from app.routers.chat import _ai_info
from app.routers.tickets import _get_visible_ticket
from app.schemas import (
    ApplyTriageRequest, ApproveRequest, AssistBundle, CitationOut, KbSuggestionOut, PointOut, RejectRequest,
    ReplyRequest, SimilarTicketOut, SuggestionOut, TicketOut, TriageOut, UserBrief,
)
from app.ai.stack import AiStack
from app.services.events import log_event
from app.workflow import sla

logger = logging.getLogger("servicedesk.assist")
router = APIRouter(prefix="/api/tickets", tags=["agent-assist"])
staff_only = require_roles(Role.agent, Role.admin)


def _suggestion_out(s: AiSuggestion) -> SuggestionOut:
    meta = json.loads(s.sources_json) if s.sources_json else {}
    return SuggestionOut(
        id=s.id, kind=s.kind, status=s.status, draft_text=s.draft_text, edited_text=s.edited_text,
        rejection_reason=s.rejection_reason,
        citations=[CitationOut(**c) for c in meta.get("citations", [])],
        grounded=bool(meta.get("grounded")), note=meta.get("note", ""), confidence=s.confidence,
        regenerated_from=s.regenerated_from, published_comment_id=s.published_comment_id,
        created_at=s.created_at, reviewed_at=s.reviewed_at,
        reviewed_by=UserBrief.model_validate(s.reviewer) if s.reviewer else None,
    )


def _get_suggestion(db: Session, ticket: Ticket, suggestion_id: int) -> AiSuggestion:
    suggestion = db.scalars(
        select(AiSuggestion).where(AiSuggestion.id == suggestion_id, AiSuggestion.ticket_id == ticket.id)
    ).first()
    if not suggestion:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Suggestion not found")
    return suggestion


@router.get("/{ticket_id}/assist", response_model=AssistBundle)
def get_assist(
    ticket_id: int, db: Session = Depends(get_db), stack: AiStack = Depends(get_stack),
    user: User = Depends(staff_only),
):
    """Summary, suggested triage, knowledge-base help, similar resolved tickets and reply drafts.
    Read-only apart from caching search vectors; nothing is sent or changed."""
    ticket = _get_visible_ticket(db, user, ticket_id)
    triage = assist.suggest_triage(ticket)
    kb = assist.kb_lookup(db, stack, user, ticket)
    found = kb.type == "answer"
    similar = assist.similar_resolved(db, stack, ticket)
    suggestions = db.scalars(
        select(AiSuggestion).where(AiSuggestion.ticket_id == ticket.id, AiSuggestion.kind == "reply")
        .order_by(AiSuggestion.id.desc()).limit(10)
    ).all()
    return AssistBundle(
        ticket_id=ticket.id,
        summary=assist.summarise(ticket),
        triage=TriageOut(
            category=triage.category, category_confidence=triage.category_confidence,
            category_confident=triage.category_confident, category_explanation=triage.category_explanation,
            priority=triage.priority, priority_confidence=triage.priority_confidence,
            priority_confident=triage.priority_confident, priority_explanation=triage.priority_explanation,
        ),
        kb=KbSuggestionOut(
            found=found,
            message="" if found else NO_ANSWER_TEXT,
            steps=[PointOut(text=p.text, citations=p.citation_numbers) for p in kb.points] if found else [],
            articles=[CitationOut(**c.__dict__) for c in kb.citations] if found else [],
        ),
        similar=[SimilarTicketOut(**s.__dict__) for s in similar],
        suggestions=[_suggestion_out(s) for s in suggestions],
        ai=_ai_info(stack),
    )


@router.post("/{ticket_id}/assist/reply", response_model=SuggestionOut, status_code=status.HTTP_201_CREATED)
def generate_reply(
    ticket_id: int, payload: ReplyRequest, db: Session = Depends(get_db), stack: AiStack = Depends(get_stack),
    user: User = Depends(staff_only),
):
    """Create (or regenerate) a DRAFT reply. Nothing is posted to the ticket."""
    ticket = _get_visible_ticket(db, user, ticket_id)
    draft = assist.build_reply_draft(db, stack, user, ticket, payload.hint, payload.tone)

    previous = db.scalars(
        select(AiSuggestion).where(
            AiSuggestion.ticket_id == ticket.id, AiSuggestion.kind == "reply",
            AiSuggestion.status == SuggestionStatus.pending.value,
        ).order_by(AiSuggestion.id.desc())
    ).all()
    # A new draft replaces any still-pending one, so there is only ever one draft to review.
    for old in previous:
        old.status = SuggestionStatus.superseded.value
    suggestion = AiSuggestion(
        ticket_id=ticket.id, kind="reply", draft_text=draft.text, status=SuggestionStatus.pending.value,
        confidence=draft.confidence, created_by=user.id, generator=f"{stack.mode}:{stack.generator.name}",
        regenerated_from=previous[0].id if previous else None,
        sources_json=json.dumps({
            "citations": [c.__dict__ for c in draft.citations], "grounded": draft.grounded, "note": draft.note,
        }),
    )
    db.add(suggestion)
    log_event(
        db, ticket.id, "ai_reply_drafted", detail=f"by user {user.id}; grounded={draft.grounded}; tone={payload.tone}",
        outcome="Reply draft created (not sent)",
    )
    db.commit()
    db.refresh(suggestion)
    return _suggestion_out(suggestion)


@router.post("/{ticket_id}/suggestions/{suggestion_id}/approve", response_model=SuggestionOut)
def approve_suggestion(
    ticket_id: int, suggestion_id: int, payload: ApproveRequest, db: Session = Depends(get_db),
    user: User = Depends(staff_only),
):
    """Publish the EXACT approved (or edited) text as a PUBLIC comment under the approving agent's name.

    Atomic: claiming the draft and creating the comment happen in one transaction. The claim is a
    compare-and-set ("UPDATE ... WHERE status = 'pending'"), so two simultaneous approvals cannot both
    succeed; the loser gets 409 and no second comment is created."""
    ticket = _get_visible_ticket(db, user, ticket_id)
    suggestion = _get_suggestion(db, ticket, suggestion_id)
    # Decided from the stored ticket, never from the request. Checked BEFORE the claim, so a refused approval
    # changes nothing: the draft stays pending and no comment or audit event is created.
    if ticket.status == Status.closed.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "This ticket is closed, so a draft cannot be published to it. Reopen the ticket first.")
    final_text = (payload.text if payload.text is not None else suggestion.draft_text).strip()
    edited = final_text != suggestion.draft_text.strip()
    new_status = SuggestionStatus.edited if edited else SuggestionStatus.approved
    try:
        claimed = db.execute(
            update(AiSuggestion)
            .where(AiSuggestion.id == suggestion.id, AiSuggestion.status == SuggestionStatus.pending.value)
            .values(
                status=new_status.value, reviewed_by=user.id, reviewed_at=datetime.now(timezone.utc),
                edited_text=final_text if edited else None,
            )
        ).rowcount
        if claimed != 1:
            db.rollback()
            raise HTTPException(status.HTTP_409_CONFLICT, f"This draft is already {suggestion.status} and cannot be approved again")
        comment = TicketComment(ticket_id=ticket.id, author_id=user.id, body=final_text, is_internal=False)
        db.add(comment)
        db.flush()
        db.execute(update(AiSuggestion).where(AiSuggestion.id == suggestion.id).values(published_comment_id=comment.id))
        log_event(
            db, ticket.id, "ai_reply_approved",
            detail=f"suggestion {suggestion.id} by user {user.id}; edited={edited}; comment {comment.id}",
            outcome="AI draft approved and published as a public comment",
        )
        db.commit()
    except HTTPException:
        raise
    except Exception:
        db.rollback()  # neither the status change nor the comment survives
        logger.exception("Approval of suggestion %s failed and was rolled back", suggestion.id)
        raise
    db.refresh(suggestion)
    logger.info("Suggestion %s approved by user id=%s (edited=%s)", suggestion.id, user.id, edited)
    return _suggestion_out(suggestion)


@router.post("/{ticket_id}/suggestions/{suggestion_id}/reject", response_model=SuggestionOut)
def reject_suggestion(
    ticket_id: int, suggestion_id: int, payload: RejectRequest, db: Session = Depends(get_db),
    user: User = Depends(staff_only),
):
    ticket = _get_visible_ticket(db, user, ticket_id)
    suggestion = _get_suggestion(db, ticket, suggestion_id)
    claimed = db.execute(
        update(AiSuggestion)
        .where(AiSuggestion.id == suggestion.id, AiSuggestion.status == SuggestionStatus.pending.value)
        .values(
            status=SuggestionStatus.rejected.value, reviewed_by=user.id, reviewed_at=datetime.now(timezone.utc),
            rejection_reason=payload.reason.strip(),
        )
    ).rowcount
    if claimed != 1:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, f"This draft is already {suggestion.status}")
    log_event(db, ticket.id, "ai_reply_rejected", detail=f"suggestion {suggestion.id} by user {user.id}: {payload.reason.strip()}", outcome="AI draft rejected; nothing was sent")
    db.commit()
    db.refresh(suggestion)
    return _suggestion_out(suggestion)


@router.post("/{ticket_id}/assist/apply-triage", response_model=TicketOut)
def apply_triage(
    ticket_id: int, payload: ApplyTriageRequest, db: Session = Depends(get_db), user: User = Depends(staff_only),
):
    """Apply the suggested category and/or priority. The suggestion is recomputed on the server (the
    client's idea of it is never trusted) and a low-confidence suggestion is refused."""
    ticket = _get_visible_ticket(db, user, ticket_id)
    triage = assist.suggest_triage(ticket)
    if not (payload.apply_category or payload.apply_priority):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Choose category and/or priority to apply")
    if payload.apply_category and not triage.category_confident:
        raise HTTPException(status.HTTP_409_CONFLICT, "No confident category suggestion; please choose one yourself")
    if payload.apply_priority and not triage.priority_confident:
        raise HTTPException(status.HTTP_409_CONFLICT, "No confident priority suggestion; please choose one yourself")
    changes = []
    if payload.apply_category and ticket.category != triage.category.value:
        changes.append(f"category {ticket.category} -> {triage.category.value}")
        ticket.category = triage.category.value
    if payload.apply_category:
        ticket.category_source = "human"  # an agent clicked Apply (even if it matched): that is a human decision
    if payload.apply_priority and ticket.priority != triage.priority:
        changes.append(f"priority {ticket.priority} -> {triage.priority}")
        ticket.priority = triage.priority
        sla.on_priority_change(db, ticket)
    if payload.apply_priority:
        ticket.priority_source = "human"
    log_event(
        db, ticket.id, "ai_triage_applied", detail=f"by user {user.id}: " + ("; ".join(changes) or "no change"),
        outcome="Applied suggested triage" if changes else "Suggestion matched the current values",
    )
    db.commit()
    db.refresh(ticket)
    return ticket


