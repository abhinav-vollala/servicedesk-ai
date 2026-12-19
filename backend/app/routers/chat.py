import json
import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.rag import RagResult, answer_question
from app.ai.stack import AiStack
from app.database import get_db
from app.deps import get_current_user, get_stack
from app.models import Conversation, Message, User
from app.schemas import AiInfo, ChatMessageOut, ChatRequest, ChatResponse, CitationOut, ConversationOut, PointOut

logger = logging.getLogger("servicedesk.chat")
router = APIRouter(prefix="/api/chat", tags=["chat"])

MAX_MESSAGES_PER_CONVERSATION = 200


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

    db.add(Message(conversation_id=convo.id, sender="user", content=payload.message))
    result: RagResult = answer_question(db, stack, user, payload.message, context_question)

    reply = Message(
        conversation_id=convo.id,
        sender="assistant",
        content=result.text,
        provider=f"{stack.mode}:{stack.generator.name}:{stack.embedder.name}",
        sources_json=json.dumps({
            "type": result.type,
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
    return ConversationOut(id=convo.id, status=convo.status, messages=out)
