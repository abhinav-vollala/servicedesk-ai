import json
import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.ai.classifier import classify
from app.ai.rag import RagResult, answer_question, is_follow_up
from app.ai.stack import AiStack
from app.database import get_db
from app.deps import get_current_user, get_stack
from app.enums import Category
from app.models import Conversation, Message, Ticket, User
from app.services.events import log_event
from app.workflow import service as workflow
from app.schemas import AiInfo, ChatMessageOut, ChatRequest, ChatResponse, CitationOut, ConversationOut, PointOut, TicketFromChatRequest, TicketOut

logger = logging.getLogger("servicedesk.chat")
router = APIRouter(prefix="/api/chat", tags=["chat"])

MAX_MESSAGES_PER_CONVERSATION = 200
MAX_CONTEXT_CHARS = 500


def _ai_info(stack: AiStack) -> AiInfo:
    return AiInfo(
        mode=stack.mode,
        mode_label="Local fallback (no IBM)" if stack.mode == "local" else "IBM watsonx",
        embedder=stack.embedder.name,
        embedder_kind=stack.embedder.kind,
        generator=stack.generator.name,
        generator_kind=stack.generator.kind,
    )


def _own_conversation(db: Session, user: User, conversation_id: int) -> Conversation:
    convo = db.get(Conversation, conversation_id)
    if not convo or convo.user_id != user.id:  # 404 for both, so ids cannot be probed
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")
    return convo


def _stored_query(message: Message) -> str | None:
    """The text that was actually searched for an assistant reply (question plus context)."""
    try:
        return json.loads(message.sources_json or "{}").get("query")
    except ValueError:
        return None


def _decode(message: Message) -> tuple[str | None, list[PointOut], list[CitationOut]]:
    if not message.sources_json:
        return None, [], []
    try:
        data = json.loads(message.sources_json)
        points = [PointOut(**p) for p in data.get("points", [])]
        return data.get("type"), points, [CitationOut(**c) for c in data.get("citations", [])]
    except (ValueError, TypeError):
        return None, [], []


@router.get("/status")
def chat_status(stack: AiStack = Depends(get_stack), _user: User = Depends(get_current_user)):
    """What is answering the user's questions (shown in the chat footer)."""
    return _ai_info(stack)


@router.post("/ask", response_model=ChatResponse)
def ask(
    payload: ChatRequest, db: Session = Depends(get_db), stack: AiStack = Depends(get_stack),
    user: User = Depends(get_current_user),
):
    if payload.conversation_id is not None:
        convo = _own_conversation(db, user, payload.conversation_id)
    else:
        convo = Conversation(user_id=user.id)
        db.add(convo)
        db.flush()

    history = list(convo.messages)
    if len(history) >= MAX_MESSAGES_PER_CONVERSATION:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This conversation is too long. Please start a new one.")

    # If our last reply was a clarifying question, this message is the answer to it, so search for
    # both messages together.
    context_question = None
    if len(history) >= 2:
        last_type = _decode(history[-1])[0]
        if history[-1].sender == "assistant" and last_type == "clarification" and history[-2].sender == "user":
            context_question = history[-2].content
        elif history[-1].sender == "assistant" and is_follow_up(payload.message) and history[-2].sender == "user":
            # A follow-up ("and on a Mac?") is searched together with what was already being discussed.
            # We reuse the previous *effective* query, so a chain of follow-ups keeps its original topic.
            context_question = (_stored_query(history[-1]) or history[-2].content)[:MAX_CONTEXT_CHARS]

    db.add(Message(conversation_id=convo.id, sender="user", content=payload.message))
    result: RagResult = answer_question(db, stack, user, payload.message, context_question)

    reply = Message(
        conversation_id=convo.id,
        sender="assistant",
        content=result.text,
        provider=f"{stack.mode}:{stack.generator.name}:{stack.embedder.name}",
        sources_json=json.dumps({
            "type": result.type,
            "query": result.query,
            "citations": [c.__dict__ for c in result.citations],
            "points": [{"text": p.text, "citations": p.citation_numbers} for p in result.points],
        }),
    )
    db.add(reply)
    db.commit()
    logger.info("Chat answered: conversation=%s type=%s citations=%s", convo.id, result.type, len(result.citations))

    assert result.classification is not None
    return ChatResponse(
        conversation_id=convo.id,
        message_id=reply.id,
        type=result.type,
        answer=result.text,
        points=[PointOut(text=p.text, citations=p.citation_numbers) for p in result.points],
        citations=[CitationOut(**c.__dict__) for c in result.citations],
        category=result.classification.category,
        category_confidence=result.classification.category_confidence,
        follow_up=result.follow_up,
        context_used=context_question is not None,
        ai=_ai_info(stack),
    )


@router.get("/conversations/{conversation_id}", response_model=ConversationOut)
def get_conversation(conversation_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    convo = _own_conversation(db, user, conversation_id)
    messages = db.scalars(select(Message).where(Message.conversation_id == convo.id).order_by(Message.id)).all()
    out = []
    for m in messages:
        kind, points, citations = _decode(m)
        out.append(ChatMessageOut(
            id=m.id, sender=m.sender, content=m.content, type=kind, points=points, citations=citations,
            created_at=m.created_at,
        ))
    ticket_id = db.scalar(select(Ticket.id).where(Ticket.conversation_id == convo.id))
    return ConversationOut(id=convo.id, status=convo.status, ticket_id=ticket_id, messages=out)


TRANSCRIPT_LIMIT = 4500
PER_MESSAGE_LIMIT = 600


@router.post("/conversations/{conversation_id}/ticket", response_model=TicketOut, status_code=status.HTTP_201_CREATED)
def create_ticket_from_conversation(
    conversation_id: int, payload: TicketFromChatRequest, db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Turn the user's own chat into a support ticket that carries the transcript. One ticket per conversation."""
    convo = _own_conversation(db, user, conversation_id)  # 404 unless it is the caller's
    messages = db.scalars(select(Message).where(Message.conversation_id == convo.id).order_by(Message.id)).all()
    user_messages = [m for m in messages if m.sender == "user"]
    if not user_messages:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This conversation has no messages to send")

    lines, cited = [], []
    for m in messages:
        who = "Employee" if m.sender == "user" else "AI assistant"
        text = " ".join(m.content.split())
        lines.append(f"{who}: {text[:PER_MESSAGE_LIMIT]}{'…' if len(text) > PER_MESSAGE_LIMIT else ''}")
        for c in _decode(m)[2]:
            label = c.document_name + (f" p.{c.page_number}" if c.page_number is not None else "")
            if label not in cited:
                cited.append(label)
    header = "Created from an AI assistant conversation. The assistant could not resolve it, or the employee asked for a person."
    body = "\n".join(lines)[:TRANSCRIPT_LIMIT]
    footer = f"\n\nKnowledge-base sources the assistant cited: {', '.join(cited)}" if cited else "\n\nThe assistant cited no sources."
    description = f"{header}\n\nTranscript:\n{body}{footer}"[:5000]
    title = (payload.title or " ".join(user_messages[0].content.split())[:120]).strip()
    if len(title) < 3:
        title = "Help requested from AI assistant"
    category = payload.category or classify(" ".join(m.content for m in user_messages)).category

    # Compare-and-set on the conversation status, so two clicks (or two tabs) create exactly one ticket.
    claimed = db.execute(
        update(Conversation).where(Conversation.id == convo.id, Conversation.status != "ticketed").values(status="ticketed")
    ).rowcount
    if claimed != 1:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "A ticket was already created from this conversation")
    ticket = Ticket(
        requester_id=user.id, title=title, description=description, category=Category(category).value,
        conversation_id=convo.id,
        category_source="human" if payload.category else "default",  # the classifier's guess is not a human decision
    )
    db.add(ticket)
    db.flush()
    ticket.ticket_number = f"TKT-{ticket.id:04d}"
    log_event(db, ticket.id, "ticket_created", detail=f"From chat conversation {convo.id} by user {user.id}", outcome="Ticket opened from AI chat")
    db.commit()
    db.refresh(ticket)
    workflow.trigger_intake(db, ticket)  # never raises
    db.refresh(ticket)
    logger.info("Ticket %s created from conversation %s", ticket.ticket_number, convo.id)
    return ticket
