"""Verify Keycloak access tokens; never accept a role from request data."""
from dataclasses import dataclass
from urllib.parse import urlparse
import os
import jwt
from jwt.exceptions import PyJWKClientConnectionError, PyJWKClientError, PyJWTError

ROLES = frozenset({"intern", "employee", "finance", "executive"})


class InvalidIdentity(Exception):
    """Missing, invalid, expired or wrong-purpose access token."""


class PermissionDenied(Exception):
    """Authenticated but not entitled to this application."""


class IdentityUnavailable(Exception):
    """Trusted key source unavailable: fail closed."""


@dataclass(frozen=True)
class Settings:
    issuer: str = "http://localhost:8080/realms/enterprise-rag"
    audience: str = "rag-api"
    browser_client: str = "rag-browser"
    max_token_seconds: int = 300

    def __post_init__(self):
        u = urlparse(self.issuer)
        if (not u.hostname or u.username or u.password or u.query or u.fragment
                or self.issuer.endswith("/")
                or not (u.scheme == "https" or
                        (u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1", "::1")))):
            raise ValueError("Issuer must be HTTPS (HTTP allowed only on loopback)")
        if not self.audience or not self.browser_client or not 1 <= self.max_token_seconds <= 300:
            raise ValueError("Invalid authentication configuration")

    @classmethod
    def from_env(cls):
        return cls(
            issuer=os.getenv("RAG_OIDC_ISSUER", cls.issuer),
            audience=os.getenv("RAG_OIDC_AUDIENCE", cls.audience),
            browser_client=os.getenv("RAG_OIDC_CLIENT", cls.browser_client),
        )

    @property
    def jwks_url(self):
        return self.issuer + "/protocol/openid-connect/certs"


@dataclass(frozen=True)
class Identity:
    subject: str
    role: str


class TokenVerifier:
    def __init__(self, config: Settings, jwks=None):
        self.config = config
        # Fixed server configuration, never an issuer/JWKS URL taken from a token.
        self.jwks = jwks if jwks is not None else jwt.PyJWKClient(
            config.jwks_url, cache_jwk_set=True, lifespan=300, timeout=5
        )

    def verify(self, token: str) -> Identity:
        if not isinstance(token, str) or not token or len(token) > 16_384:
            raise InvalidIdentity("invalid_token_format")
        try:
            header = jwt.get_unverified_header(token)
            # Reject algorithm confusion and tokens without an identifiable signing key
            # before any request to the identity service.
            if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str) or not header["kid"]:
                raise InvalidIdentity("unsupported_signing_header")
            key = self.jwks.get_signing_key_from_jwt(token).key
            claims = jwt.decode(
                token, key, algorithms=["RS256"],
                issuer=self.config.issuer, audience=self.config.audience, leeway=5,
                options={"require": ["exp", "iat", "iss", "aud", "sub", "typ", "azp"]},
            )
        except PyJWKClientConnectionError:
            raise IdentityUnavailable() from None
        except (PyJWTError, PyJWKClientError, TypeError, ValueError, OverflowError) as exc:
            claim = getattr(exc, "claim", None)
            if claim in ("exp", "iat", "iss", "aud", "sub", "typ", "azp"):
                raise InvalidIdentity("missing_" + claim) from None
            raise InvalidIdentity(type(exc).__name__) from None

        # Keycloak access-token purpose and approved interactive client.
        # An ID token, refresh token or another client's token is not API authorization.
        if claims["typ"] != "Bearer" or claims["azp"] != self.config.browser_client:
            raise InvalidIdentity("wrong_token_purpose_or_client")
        if (not isinstance(claims["sub"], str) or not claims["sub"].strip()
                or type(claims["iat"]) is not int or type(claims["exp"]) is not int
                or not 0 < claims["exp"] - claims["iat"] <= self.config.max_token_seconds):
            raise InvalidIdentity("invalid_subject_or_lifetime")

        # Keycloak manages this role assignment. Only roles for THIS resource client
        # are considered; realm/admin roles and other clients' roles grant no RAG access.
        resources = claims.get("resource_access")
        resource = resources.get(self.config.audience) if isinstance(resources, dict) else None
        roles = resource.get("roles") if isinstance(resource, dict) else None
        # V2.2 accepts exactly one role; do not infer a hierarchy or union privileges.
        if not isinstance(roles, list) or len(roles) != 1 or not isinstance(roles[0], str) or roles[0] not in ROLES:
            raise PermissionDenied("missing_or_ambiguous_rag_role")
        return Identity(subject=claims["sub"], role=roles[0])
