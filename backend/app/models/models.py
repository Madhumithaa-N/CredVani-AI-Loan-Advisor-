from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Unicode,
    UnicodeText,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from app.db.database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class SupportedLanguage(Base):
    __tablename__ = "SupportedLanguages"

    language_id = Column(Integer, primary_key=True, autoincrement=True)
    language_code = Column(String(16), unique=True, nullable=False, index=True)
    language_name = Column(Unicode(64), nullable=False)
    native_name = Column(Unicode(64), nullable=False)
    is_enabled = Column(Boolean, nullable=False, default=True)
    is_rtl = Column(Boolean, nullable=False, default=False)
    display_order = Column(Integer, nullable=False, default=100)


class User(Base):
    __tablename__ = "Users"

    user_id = Column(Integer, primary_key=True, autoincrement=True)
    full_name = Column(Unicode(150), nullable=False)
    email = Column(String(255), unique=True, nullable=False, index=True)
    mobile_number = Column(String(20), unique=True, nullable=False, index=True)
    password_hash = Column(String(512), nullable=False)
    preferred_language = Column(String(16), nullable=False, default="kn")
    is_verified = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)

    profile = relationship("UserProfile", back_populates="user", uselist=False, cascade="all, delete-orphan")
    loan_preferences = relationship("UserLoanPreference", back_populates="user", cascade="all, delete-orphan")
    conversations = relationship("ChatConversation", back_populates="user", cascade="all, delete-orphan")
    refresh_tokens = relationship("RefreshToken", back_populates="user", cascade="all, delete-orphan")


class UserProfile(Base):
    __tablename__ = "UserProfiles"

    profile_id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("Users.user_id", ondelete="CASCADE"), unique=True, nullable=False, index=True)
    age = Column(Integer, nullable=True)
    occupation = Column(Unicode(120), nullable=True)
    monthly_income = Column(Numeric(14, 2), nullable=True)
    employment_type = Column(String(64), nullable=True)
    location = Column(Unicode(120), nullable=True)
    user_category = Column(String(64), nullable=True, default="general")
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)

    user = relationship("User", back_populates="profile")


class LoanCategory(Base):
    __tablename__ = "LoanCategories"

    category_id = Column(Integer, primary_key=True, autoincrement=True)
    category_slug = Column(String(64), unique=True, nullable=False, index=True)
    category_name = Column(Unicode(120), nullable=False)
    description = Column(UnicodeText, nullable=False)
    icon = Column(String(64), nullable=False)
    status = Column(String(32), nullable=False, default="active")

    products = relationship("LoanProduct", back_populates="category", cascade="all, delete-orphan")


class LoanProduct(Base):
    __tablename__ = "LoanProducts"

    loan_id = Column(Integer, primary_key=True, autoincrement=True)
    category_id = Column(Integer, ForeignKey("LoanCategories.category_id", ondelete="CASCADE"), nullable=False, index=True)
    lender_name = Column(Unicode(150), nullable=False)
    loan_name = Column(Unicode(180), nullable=False)
    interest_rate = Column(Float, nullable=False)
    minimum_amount = Column(Numeric(14, 2), nullable=False)
    maximum_amount = Column(Numeric(14, 2), nullable=False)
    maximum_tenure = Column(Integer, nullable=False)  # in months
    eligibility_criteria = Column(UnicodeText, nullable=False)
    processing_fee = Column(Unicode(120), nullable=False)
    official_source_url = Column(String(500), nullable=False)
    last_verified_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)

    category = relationship("LoanCategory", back_populates="products")
    sync_record = relationship("LoanProductSyncRecord", back_populates="loan_product", uselist=False, cascade="all, delete-orphan")
    histories = relationship("LoanProductHistory", back_populates="loan_product", cascade="all, delete-orphan")


class UserLoanPreference(Base):
    __tablename__ = "UserLoanPreferences"

    preference_id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("Users.user_id", ondelete="CASCADE"), nullable=False, index=True)
    loan_category = Column(String(64), nullable=False)
    requested_amount = Column(Numeric(14, 2), nullable=False)
    loan_purpose = Column(Unicode(255), nullable=True)
    preferred_tenure = Column(Integer, nullable=False)  # in months
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)

    user = relationship("User", back_populates="loan_preferences")


class ChatConversation(Base):
    __tablename__ = "ChatConversations"

    conversation_id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("Users.user_id", ondelete="CASCADE"), nullable=True, index=True)
    language = Column(String(16), nullable=False, default="kn")
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)

    user = relationship("User", back_populates="conversations")
    messages = relationship("ChatMessage", back_populates="conversation", cascade="all, delete-orphan")


class ChatMessage(Base):
    __tablename__ = "ChatMessages"

    message_id = Column(Integer, primary_key=True, autoincrement=True)
    conversation_id = Column(Integer, ForeignKey("ChatConversations.conversation_id", ondelete="CASCADE"), nullable=False, index=True)
    sender = Column(String(20), nullable=False)  # 'user' | 'ai'
    message = Column(UnicodeText, nullable=False)
    language = Column(String(16), nullable=False, default="kn")
    timestamp = Column(DateTime(timezone=True), nullable=False, default=utc_now)

    conversation = relationship("ChatConversation", back_populates="messages")


class RefreshToken(Base):
    __tablename__ = "RefreshTokens"

    token_id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("Users.user_id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = Column(String(128), unique=True, nullable=False, index=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    revoked_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)

    user = relationship("User", back_populates="refresh_tokens")


class OtpVerificationToken(Base):
    __tablename__ = "OtpVerificationTokens"

    otp_id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("Users.user_id", ondelete="CASCADE"), nullable=False, index=True)
    channel = Column(String(16), nullable=False)  # 'email' | 'mobile'
    target = Column(String(255), nullable=False)
    otp_hash = Column(String(128), nullable=False)
    purpose = Column(String(32), nullable=False, default="verify_account")
    expires_at = Column(DateTime(timezone=True), nullable=False)
    consumed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)


class PasswordResetToken(Base):
    __tablename__ = "PasswordResetTokens"

    reset_id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("Users.user_id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = Column(String(128), unique=True, nullable=False, index=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    used_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)


class BankSyncStatus(Base):
    __tablename__ = "BankSyncStatuses"

    sync_status_id = Column(Integer, primary_key=True, autoincrement=True)
    bank_code = Column(String(64), unique=True, nullable=False, index=True)
    bank_name = Column(Unicode(150), nullable=False)
    status = Column(String(32), nullable=False, default="idle")  # idle | running | success | partial_success | failed
    last_attempted_at = Column(DateTime(timezone=True), nullable=True)
    last_success_at = Column(DateTime(timezone=True), nullable=True)
    total_extracted = Column(Integer, nullable=False, default=0)
    inserted_count = Column(Integer, nullable=False, default=0)
    updated_count = Column(Integer, nullable=False, default=0)
    unchanged_count = Column(Integer, nullable=False, default=0)
    skipped_invalid_count = Column(Integer, nullable=False, default=0)
    retry_count = Column(Integer, nullable=False, default=0)
    error_message = Column(UnicodeText, nullable=True)
    sources_json = Column(UnicodeText, nullable=True)
    next_scheduled_run_at = Column(DateTime(timezone=True), nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utc_now, onupdate=utc_now)


class LoanProductSyncRecord(Base):
    __tablename__ = "LoanProductSyncRecords"
    __table_args__ = (
        UniqueConstraint("bank_code", "external_product_id", name="uq_sync_bank_external_product"),
    )

    sync_id = Column(Integer, primary_key=True, autoincrement=True)
    loan_id = Column(Integer, ForeignKey("LoanProducts.loan_id", ondelete="CASCADE"), unique=True, nullable=False, index=True)
    bank_code = Column(String(64), nullable=False, index=True)
    external_product_id = Column(String(120), nullable=False, index=True)
    canonical_source_url = Column(String(500), nullable=False, index=True)
    content_hash = Column(String(64), nullable=False)
    interest_rate_max = Column(Float, nullable=True)
    rate_benchmark = Column(Unicode(120), nullable=True)
    rate_type = Column(String(64), nullable=True)
    published_effective_date = Column(String(64), nullable=True)
    strict_db_sync_eligible = Column(Boolean, nullable=False, default=False)
    raw_metadata_json = Column(UnicodeText, nullable=True)
    last_seen_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)
    last_updated_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)

    loan_product = relationship("LoanProduct", back_populates="sync_record")


class LoanProductHistory(Base):
    __tablename__ = "LoanProductHistories"

    history_id = Column(Integer, primary_key=True, autoincrement=True)
    loan_id = Column(Integer, ForeignKey("LoanProducts.loan_id", ondelete="CASCADE"), nullable=False, index=True)
    bank_code = Column(String(64), nullable=False, index=True)
    external_product_id = Column(String(120), nullable=False)
    previous_interest_rate = Column(Float, nullable=True)
    new_interest_rate = Column(Float, nullable=True)
    previous_min_amount = Column(Numeric(14, 2), nullable=True)
    new_min_amount = Column(Numeric(14, 2), nullable=True)
    previous_max_amount = Column(Numeric(14, 2), nullable=True)
    new_max_amount = Column(Numeric(14, 2), nullable=True)
    previous_tenure = Column(Integer, nullable=True)
    new_tenure = Column(Integer, nullable=True)
    previous_processing_fee = Column(Unicode(120), nullable=True)
    new_processing_fee = Column(Unicode(120), nullable=True)
    previous_effective_date = Column(String(64), nullable=True)
    new_effective_date = Column(String(64), nullable=True)
    change_summary = Column(UnicodeText, nullable=False)
    changed_at = Column(DateTime(timezone=True), nullable=False, default=utc_now)

    loan_product = relationship("LoanProduct", back_populates="histories")


Index("ix_loan_products_category_rate", LoanProduct.category_id, LoanProduct.interest_rate)
Index("ix_chat_messages_conv_time", ChatMessage.conversation_id, ChatMessage.timestamp)
Index("ix_loan_product_histories_loan_time", LoanProductHistory.loan_id, LoanProductHistory.changed_at)

