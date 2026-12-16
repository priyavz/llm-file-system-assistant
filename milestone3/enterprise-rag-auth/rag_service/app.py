"""Local single-tenant authenticated HTTP API. No trace-reading route."""
import json
import logging
from typing import Annotated, Literal
from fastapi import Depends, FastAPI, HTTPException, Response
from fastapi.security import OAuth2AuthorizationCodeBearer
from pydantic import BaseModel, ConfigDict, Field

from .adapter import ask_existing_rag
from .auth import (
    Settings, TokenVerifier, Identity, InvalidIdentity,
    PermissionDenied, IdentityUnavailable,
)

audit = logging.getLogger("uvicorn.error")
Role = Literal["intern", "employee", "finance", "executive"]


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: Annotated[str, Field(min_length=1, max_length=2000)]


class Citation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ref: int
    doc_id: str
    title: str
    chunk_id: str
    excerpt: str


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str
    user_role: Role
    answer: str
    citations: list[Citation]
    grounded: bool
    trace_id: Annotated[str, Field(pattern=r"^tr_[0-9a-f]{32}$")]


def create_app(settings=None, verifier=None, engine=None):
    settings = settings if settings is not None else Settings.from_env()
    verifier = verifier if verifier is not None else TokenVerifier(settings)
    engine = engine if engine is not None else ask_existing_rag
    oauth = OAuth2AuthorizationCodeBearer(
        authorizationUrl=settings.issuer + "/protocol/openid-connect/auth",
        tokenUrl=settings.issuer + "/protocol/openid-connect/token",
        scopes={"openid": "Sign in"},
        auto_error=False,
    )
    app = FastAPI(
        title="Enterprise RAG V3.1",
        version="3.1.0",
        swagger_ui_init_oauth={
            "clientId": settings.browser_client,
            "usePkceWithAuthorizationCodeGrant": True,
            "scopes": ["openid"],
        },
        redoc_url=None,
    )

    def authenticate(token: Annotated[str | None, Depends(oauth)]) -> Identity:
        try:
            return verifier.verify(token)
        except InvalidIdentity:
            raise HTTPException(401, "Invalid or missing access token",
                                headers={"WWW-Authenticate": "Bearer"}) from None
        except PermissionDenied:
            raise HTTPException(403, "No authorized RAG role") from None
        except IdentityUnavailable:
            raise HTTPException(503, "Identity service unavailable") from None

    @app.get("/health")
    def health():
        # Liveness only; does not imply that Keycloak/Cohere/index is ready.
        return {"status": "alive"}

    @app.get("/api/v1/me")
    def me(identity: Annotated[Identity, Depends(authenticate)], response: Response):
        response.headers["Cache-Control"] = "no-store"
        return {"subject": identity.subject, "role": identity.role}

    @app.post("/api/v1/ask", response_model=Answer)
    def ask(request: Question, identity: Annotated[Identity, Depends(authenticate)], response: Response):
        response.headers["Cache-Control"] = "no-store"
        try:
            answer = Answer.model_validate(engine(request.question, identity.role))
            if answer.user_role != identity.role or answer.question != request.question:
                raise ValueError("RAG response context mismatch")
        except Exception as exc:
            # No exception message, provider error, token, prompt, or text in logs/response.
            audit.warning("rag_engine_failure type=%s", type(exc).__name__)
            raise HTTPException(503, "Answer service unavailable") from None

        # Link the existing trace to a verified subject for trusted operators.
        # No raw question, token, claim text or citation excerpts are logged.
        audit.info(json.dumps({
            "event": "authenticated_rag_answer",
            "subject": identity.subject,
            "role": identity.role,
            "trace_id": answer.trace_id,
            "grounded": answer.grounded,
        }))
        return answer

    return app


app = create_app()
