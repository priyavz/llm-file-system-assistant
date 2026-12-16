"""Only this HTTPS API is exposed to users; local CLI is operator-only."""
import logging
from typing import Annotated
from fastapi import FastAPI, Depends, HTTPException, Response
from fastapi.security import OAuth2AuthorizationCodeBearer
from pydantic import BaseModel, ConfigDict, Field
from .config import BROWSER, ISSUER, TENANTS
from .identity import InvalidIdentity, Denied, Unavailable, TokenVerifier, LivePolicy
from .vault import Vault

log = logging.getLogger("uvicorn.error")


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: Annotated[str, Field(min_length=1, max_length=2000)]


def create_app(verifier, policy, engine, screen=None, pii_store=None):
    oauth = OAuth2AuthorizationCodeBearer(
        authorizationUrl=ISSUER + "/protocol/openid-connect/auth",
        tokenUrl=ISSUER + "/protocol/openid-connect/token",
        scopes={"openid": "Sign in"}, auto_error=False,
    )
    app = FastAPI(title="Enterprise RAG V3.2 Secure", version="3.2.0", redoc_url=None,
                  swagger_ui_init_oauth={"clientId": BROWSER,
                                         "usePkceWithAuthorizationCodeGrant": True,
                                         "scopes": ["openid"]})

    @app.middleware("http")
    async def no_store(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    def authenticate(token: Annotated[str | None, Depends(oauth)]):
        try:
            return verifier.verify(token)
        except InvalidIdentity:
            raise HTTPException(401, "Invalid or missing access token",
                                headers={"WWW-Authenticate": "Bearer"}) from None
        except Unavailable:
            raise HTTPException(503, "Identity service unavailable") from None

    def memberships(subject):
        try:
            return policy.memberships(subject)
        except Denied:
            raise HTTPException(403, "Not authorized") from None
        except Unavailable:
            raise HTTPException(503, "Authorization service unavailable") from None

    @app.get("/health")
    def health():
        return {"status": "alive"}

    @app.get("/api/v1/me")
    def me(subject: Annotated[str, Depends(authenticate)]):
        return {"subject": subject, "memberships": memberships(subject)}

    @app.post("/api/v1/tenants/{tenant}/ask")
    def ask(tenant: str, request: Question, subject: Annotated[str, Depends(authenticate)]):
        # No engine invocation, index lookup, or context reading until authorized.
        role = memberships(subject).get(tenant)
        if tenant not in TENANTS or role is None:
            raise HTTPException(403, "Not authorized")
        try:
            question = screen.redact(request.question) if screen else request.question
            answer = engine(question, tenant, role, subject)
            if answer["user_role"] != role or answer["question"] != question:
                raise ValueError("Answer context mismatch")
        except Exception as exc:
            log.warning("secure_rag_failure type=%s", type(exc).__name__)
            raise HTTPException(503, "Answer service unavailable") from None
        # Detect revocation during generation before returning anything to caller.
        if memberships(subject).get(tenant) != role:
            raise HTTPException(403, "Not authorized")
        log.info("rag_answer tenant=%s role=%s trace_id=%s", tenant, role, answer["trace_id"])
        return answer

    @app.get("/api/v1/tenants/{tenant}/pii/{record}/{field}")
    def pii(tenant: str, record: str, field: str, subject: Annotated[str, Depends(authenticate)]):
        import re
        from .demo_data import PII_FIELDS
        def authorized():
            try:
                return tenant in TENANTS and policy.can_read_pii(subject, tenant)
            except Denied:
                return False
            except Unavailable:
                raise HTTPException(503, "Authorization service unavailable") from None
        if not authorized():
            raise HTTPException(403, "Not authorized")
        if not re.fullmatch(r"EMP-[0-9]{3}", record) or field not in PII_FIELDS or pii_store is None:
            raise HTTPException(404, "Record not found")
        try:
            value = pii_store.read(tenant, "pii_"+record+"_"+field)["value"]
        except FileNotFoundError:
            raise HTTPException(404, "Record not found") from None
        except Exception:
            raise HTTPException(503, "Record service unavailable") from None
        if not authorized():
            raise HTTPException(403, "Not authorized")
        # Never log the field value or return it to the RAG engine/model.
        log.info("pii_read tenant=%s subject=%s record=%s field=%s", tenant, subject, record, field)
        return {"record": record, "field": field, "value": value}

    return app


def build_app():
    from .engine import SecureEngine
    vault = Vault()
    from .pii import PIIScreen
    from .crypto_store import EncryptedStore
    screen = PIIScreen.local()
    store = EncryptedStore(vault)
    return create_app(TokenVerifier(), LivePolicy(vault), SecureEngine(vault, store, screen).ask, screen, store)
