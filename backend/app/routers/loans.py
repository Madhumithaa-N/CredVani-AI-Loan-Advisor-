import json
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.models.models import (
    BankSyncStatus,
    LoanCategory,
    LoanProduct,
    LoanProductHistory,
)
from app.services.scheduler import get_scheduler_status

router = APIRouter(prefix="/loans", tags=["Loans"])


@router.get("/categories")
def get_loan_categories(db: Session = Depends(get_db)):
    cats = db.query(LoanCategory).filter_by(status="active").order_by(LoanCategory.category_id.asc()).all()
    return [
        {
            "category_id": c.category_id,
            "category_slug": c.category_slug,
            "category_name": c.category_name,
            "description": c.description,
            "icon": c.icon,
            "status": c.status,
        }
        for c in cats
    ]


@router.get("/sync-status")
def get_bank_sync_status(db: Session = Depends(get_db)):
    statuses = db.query(BankSyncStatus).order_by(BankSyncStatus.bank_code.asc()).all()
    banks = []
    for row in statuses:
        sources = {}
        if row.sources_json:
            try:
                sources = json.loads(row.sources_json)
            except ValueError:
                sources = {}
        banks.append(
            {
                "bank_code": row.bank_code,
                "bank_name": row.bank_name,
                "status": row.status,
                "last_attempted_at": row.last_attempted_at,
                "last_success_at": row.last_success_at,
                "next_scheduled_run_at": row.next_scheduled_run_at,
                "total_extracted": row.total_extracted,
                "inserted_count": row.inserted_count,
                "updated_count": row.updated_count,
                "unchanged_count": row.unchanged_count,
                "skipped_invalid_count": row.skipped_invalid_count,
                "retry_count": row.retry_count,
                "error_message": row.error_message,
                "sources": sources,
                "updated_at": row.updated_at,
            }
        )
    return {
        "scheduler": get_scheduler_status(),
        "banks": banks,
    }


@router.get("")
def list_loan_products(
    category: Optional[str] = Query(None),
    lender: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    query = db.query(LoanProduct).join(LoanCategory)
    if category:
        query = query.filter(LoanCategory.category_slug == category)
    if lender:
        query = query.filter(LoanProduct.lender_name.ilike(f"%{lender.strip()}%"))
    rows = query.order_by(LoanProduct.interest_rate.asc()).all()
    return [
        {
            "loan_id": p.loan_id,
            "category_id": p.category_id,
            "category_slug": p.category.category_slug,
            "lender_name": p.lender_name,
            "loan_name": p.loan_name,
            "interest_rate": p.interest_rate,
            "minimum_amount": float(p.minimum_amount),
            "maximum_amount": float(p.maximum_amount),
            "maximum_tenure": p.maximum_tenure,
            "eligibility_criteria": p.eligibility_criteria,
            "processing_fee": p.processing_fee,
            "official_source_url": p.official_source_url,
            "last_verified_at": p.last_verified_at,
        }
        for p in rows
    ]


@router.get("/{loan_id}/history")
def get_loan_product_history(loan_id: int, db: Session = Depends(get_db)):
    loan = db.query(LoanProduct).filter_by(loan_id=loan_id).first()
    if not loan:
        raise HTTPException(status_code=404, detail={"code": "LOAN_NOT_FOUND", "message": "Loan product not found."})
    rows = (
        db.query(LoanProductHistory)
        .filter_by(loan_id=loan_id)
        .order_by(LoanProductHistory.changed_at.desc())
        .limit(50)
        .all()
    )
    return [
        {
            "history_id": h.history_id,
            "loan_id": h.loan_id,
            "bank_code": h.bank_code,
            "external_product_id": h.external_product_id,
            "previous_interest_rate": h.previous_interest_rate,
            "new_interest_rate": h.new_interest_rate,
            "previous_min_amount": float(h.previous_min_amount) if h.previous_min_amount is not None else None,
            "new_min_amount": float(h.new_min_amount) if h.new_min_amount is not None else None,
            "previous_max_amount": float(h.previous_max_amount) if h.previous_max_amount is not None else None,
            "new_max_amount": float(h.new_max_amount) if h.new_max_amount is not None else None,
            "previous_tenure": h.previous_tenure,
            "new_tenure": h.new_tenure,
            "previous_processing_fee": h.previous_processing_fee,
            "new_processing_fee": h.new_processing_fee,
            "previous_effective_date": h.previous_effective_date,
            "new_effective_date": h.new_effective_date,
            "change_summary": h.change_summary,
            "changed_at": h.changed_at,
        }
        for h in rows
    ]


@router.get("/{loan_id}")
def get_loan_product(loan_id: int, db: Session = Depends(get_db)):
    p = db.query(LoanProduct).filter_by(loan_id=loan_id).first()
    if not p:
        raise HTTPException(status_code=404, detail={"code": "LOAN_NOT_FOUND", "message": "Loan product not found."})
    return {
        "loan_id": p.loan_id,
        "category_id": p.category_id,
        "category_slug": p.category.category_slug,
        "lender_name": p.lender_name,
        "loan_name": p.loan_name,
        "interest_rate": p.interest_rate,
        "minimum_amount": float(p.minimum_amount),
        "maximum_amount": float(p.maximum_amount),
        "maximum_tenure": p.maximum_tenure,
        "eligibility_criteria": p.eligibility_criteria,
        "processing_fee": p.processing_fee,
        "official_source_url": p.official_source_url,
        "last_verified_at": p.last_verified_at,
    }
