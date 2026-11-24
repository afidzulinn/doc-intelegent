"""Request schemas for the public HTTP API."""

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str
    password: str


class ReviewPatchRequest(BaseModel):
    target_type: str = Field(..., pattern="^(field|kk_member|doc_type)$")
    target_id: str
    new_value: str
    reason: str = Field(default="Verified against source document", min_length=3)


class QueryRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=1000)
    document_id: str | None = None
    top_k: int = Field(default=4, ge=1, le=10)
    retrieval_mode: str = Field(default="hybrid", pattern="^(keyword|dense|hybrid)$")
    context_reduction: str = Field(default="full", pattern="^(full|scr_medium|scr_minimal)$")


class RevokeAccessRequest(BaseModel):
    user_id: str
    revoked_permissions: list[str] | None = None  # None means revoke entire account
