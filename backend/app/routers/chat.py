import re
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException
from google import genai
from google.genai import types
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import get_current_user, get_optional_user
from app.db.database import get_db
from app.models.models import (
    BankSyncStatus,
    ChatConversation,
    ChatMessage,
    LoanCategory,
    LoanProduct,
    User,
)
from app.schemas.schemas import ChatMessageRequest

router = APIRouter(prefix="/chat", tags=["Multilingual AI Advisor"])
settings = get_settings()

LANGUAGE_NAME_MAP = {
    "en": "English",
    "kn": "Kannada (ಕನ್ನಡ)",
    "ta": "Tamil (தமிழ்)",
    "hi": "Hindi (हिन्दी)",
    "te": "Telugu (తెలుగు)",
    "ml": "Malayalam (മലയാളം)",
    "mr": "Marathi (मराठी)",
    "ur": "Urdu (اردو)",
    "bn": "Bengali (বাংলা)",
    "gu": "Gujarati (ગુજરાતી)",
    "pa": "Punjabi (ਪੰਜਾਬੀ)",
    "or": "Odia (ଓଡ଼ିଆ)",
    "as": "Assamese (অসমীয়া)",
    "kok": "Konkani (कोंकणी)",
}

_CATEGORY_HINTS = {
    "home": ("home", "housing", "flat", "apartment", "house", "top up", "top-up", "ghar", "मकान", "ಮನೆ"),
    "personal": ("personal", "xpress", "instant loan", "wedding", "medical", "पर्सनल", "ವೈಯಕ್ತಿಕ"),
    "education": ("education", "student", "study", "abroad", "vidya", "ed-vantage", "शिक्षा", "ಶಿಕ್ಷಣ"),
    "vehicle": ("vehicle", "car", "auto", "bike", "two wheeler", "ev ", "वाहन", "ವಾಹನ"),
    "business": ("business", "msme", "mudra", "cgtmse", "enterprise", "sme", "shop", "व्यापार", "ವ್ಯವಹಾರ"),
    "gold": ("gold", "jewel", "jewellery", "swarna", "सोना", "ಚಿನ್ನ"),
    "lap": ("loan against property", "lap", "mortgage", "property"),
    "credit_line": ("credit card", "credit line", "overdraft", "card", "kfs"),
    "women": ("women", "mahila", "stree", "stand-up", "asmita", "महिला", "ಮಹಿಳೆ"),
    "disability": ("disab", "divyang", "nhfdc", "udid", "handicap"),
    "agriculture": ("agri", "kcc", "kisan", "crop", "farm", "tractor", "dairy", "किसान", "ಕೃಷಿ"),
}


def build_grounded_loan_context(db: Session, query_text: str, limit: int = 8) -> str:
    """
    Retrieve pre-updated loan data directly from CredVaniAI_DB (read-only).
    Never initiates live web scraping during chatbot queries.
    """
    low = (query_text or "").lower()
    matched_categories: List[str] = [
        slug
        for slug, hints in _CATEGORY_HINTS.items()
        if any(hint in low for hint in hints)
    ]

    lender_filters: List[str] = []
    if "sbi" in low or "state bank" in low:
        lender_filters.append("State Bank of India")
    if "canara" in low:
        lender_filters.append("Canara")
    if "icici" in low:
        lender_filters.append("ICICI")

    query = db.query(LoanProduct).join(LoanCategory)
    if matched_categories:
        query = query.filter(LoanCategory.category_slug.in_(matched_categories))
    if lender_filters:
        from sqlalchemy import or_

        query = query.filter(or_(*(LoanProduct.lender_name.ilike(f"%{lf}%") for lf in lender_filters)))

    products = query.order_by(LoanProduct.interest_rate.asc()).limit(limit).all()
    if not products and (matched_categories or lender_filters):
        # Fallback within broader DB catalog when combination filter is too narrow
        broad = db.query(LoanProduct).join(LoanCategory)
        if matched_categories:
            broad = broad.filter(LoanCategory.category_slug.in_(matched_categories))
        products = broad.order_by(LoanProduct.interest_rate.asc()).limit(limit).all()
    if not products:
        products = (
            db.query(LoanProduct)
            .join(LoanCategory)
            .order_by(LoanProduct.last_verified_at.desc(), LoanProduct.interest_rate.asc())
            .limit(limit)
            .all()
        )

    if not products:
        return ""

    sync_rows = db.query(BankSyncStatus).order_by(BankSyncStatus.bank_code.asc()).all()
    sync_summary = ", ".join(
        f"{s.bank_name}: {s.status} (last_success={s.last_success_at.isoformat() if s.last_success_at else 'seed'})"
        for s in sync_rows
    )

    lines = [
        "Pre-updated CredVaniAI database loan records (do NOT trigger scraping; cite these verified figures where relevant):"
    ]
    if sync_summary:
        lines.append(f"Bank sync freshness: {sync_summary}")

    for p in products:
        sr = p.sync_record
        rate_txt = f"{p.interest_rate:.2f}% p.a."
        if sr and sr.interest_rate_max and sr.interest_rate_max > p.interest_rate:
            rate_txt = f"{p.interest_rate:.2f}%–{sr.interest_rate_max:.2f}% p.a."
        if sr and sr.rate_benchmark:
            rate_txt = f"{rate_txt} ({sr.rate_benchmark})"
        tenure_txt = f"up to {p.maximum_tenure} months" if p.maximum_tenure else "as per scheme norms"
        eff_txt = f", effective {sr.published_effective_date}" if sr and sr.published_effective_date else ""
        clean_elig = " ".join((p.eligibility_criteria or "").split())[:220]
        lines.append(
            f"- [{p.category.category_slug}] {p.lender_name} — {p.loan_name}: "
            f"ROI {rate_txt}{eff_txt}; Amount ₹{float(p.minimum_amount):,.0f}–₹{float(p.maximum_amount):,.0f}; "
            f"Tenure {tenure_txt}; Fee: {p.processing_fee}; "
            f"Eligibility: {clean_elig}; "
            f"Source: {p.official_source_url}"
        )
    return "\n".join(lines)


@router.post("/message")
def send_chat_message(
    payload: ChatMessageRequest,
    current_user: Optional[User] = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    if not settings.GEMINI_API_KEY:
        raise HTTPException(
            status_code=503,
            detail={"code": "GEMINI_API_KEY_MISSING", "message": "GEMINI_API_KEY is not configured on the server."},
        )

    conv: Optional[ChatConversation] = None
    if payload.conversation_id:
        conv = db.query(ChatConversation).filter_by(conversation_id=payload.conversation_id).first()
        if conv and conv.user_id and (not current_user or conv.user_id != current_user.user_id):
            raise HTTPException(status_code=403, detail={"code": "FORBIDDEN", "message": "Access denied."})

    if not conv:
        conv = ChatConversation(
            user_id=current_user.user_id if current_user else None,
            language=payload.language,
        )
        db.add(conv)
        db.flush()

    user_msg = ChatMessage(
        conversation_id=conv.conversation_id,
        sender="user",
        message=payload.message,
        language=payload.language,
    )
    db.add(user_msg)
    db.flush()

    target_lang = LANGUAGE_NAME_MAP.get(payload.language, "English")
    grounded_context = build_grounded_loan_context(db, payload.message)
    system_prompt = (
        f"You are CredVani AI, a trusted Indian multilingual financial and loan advisor. "
        f"Respond EXCLUSIVELY in {target_lang}. "
        f"Do NOT mix unnecessary English sentences or add English translations underneath. "
        f"Only keep unavoidable official bank names (SBI, Canara Bank, HDFC, ICICI, Axis, NABARD), URLs, and standard identifiers (EMI, CIBIL, KCC, MSME, FOIR, APR). "
        f"Explain interest rates, eligibility criteria, processing fees, repayment tenure, and relevant Indian government schemes (PMAY, MUDRA, CGTMSE, Stand-Up India, KCC, NHFDC Divyangjan) in simple, friendly everyday regional language."
    )
    if grounded_context:
        system_prompt = f"{system_prompt}\n\n{grounded_context}"

    try:
        client = genai.Client(api_key=settings.GEMINI_API_KEY)
        ai_resp = client.models.generate_content(
            model="gemini-4-hydrogen",
            contents=payload.message,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
            ),
        )
        reply_text = (ai_resp.text or "").strip()
        if not reply_text:
            raise RuntimeError("Empty model response.")
    except Exception as exc:
        db.rollback()
        raise HTTPException(status_code=502, detail={"code": "AI_UPSTREAM_ERROR", "message": str(exc)})

    ai_msg = ChatMessage(
        conversation_id=conv.conversation_id,
        sender="ai",
        message=reply_text,
        language=payload.language,
    )
    db.add(ai_msg)
    db.commit()

    return {
        "conversation_id": conv.conversation_id,
        "language": payload.language,
        "reply": reply_text,
        "timestamp": ai_msg.timestamp,
    }


@router.get("/conversations")
def list_user_conversations(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    convs = (
        db.query(ChatConversation)
        .filter_by(user_id=current_user.user_id)
        .order_by(ChatConversation.created_at.desc())
        .limit(20)
        .all()
    )
    return [
        {
            "conversation_id": c.conversation_id,
            "language": c.language,
            "created_at": c.created_at,
            "messages": [
                {
                    "message_id": m.message_id,
                    "sender": m.sender,
                    "message": m.message,
                    "language": m.language,
                    "timestamp": m.timestamp,
                }
                for m in c.messages
            ],
        }
        for c in convs
    ]
