"""Authenticate signed Keycloak tokens; obtain live memberships separately."""
import ssl
import uuid
import jwt
import httpx
from .config import ADMIN, ISSUER, AUDIENCE, BROWSER, POLICY_CLIENT, CA, TENANTS, ROLES


class InvalidIdentity(Exception):
    pass


class Denied(Exception):
    pass


class Unavailable(Exception):
    pass


class TokenVerifier:
    def __init__(self, jwks=None):
        self.jwks = jwks or jwt.PyJWKClient(
            ISSUER + "/protocol/openid-connect/certs",
            ssl_context=ssl.create_default_context(cafile=str(CA)), timeout=5,
        )

    def verify(self, token):
        if not isinstance(token, str) or not token or len(token) > 16384:
            raise InvalidIdentity()
        try:
            header = jwt.get_unverified_header(token)
            if header.get("alg") != "RS256" or not isinstance(header.get("kid"), str) or not header["kid"]:
                raise InvalidIdentity()
            key = self.jwks.get_signing_key_from_jwt(token).key
            d = jwt.decode(token, key, algorithms=["RS256"], issuer=ISSUER, audience=AUDIENCE,
                           options={"require": ["sub", "iss", "aud", "exp", "iat", "typ", "azp"]})
            if d["typ"] != "Bearer" or d["azp"] != BROWSER:
                raise InvalidIdentity()
            if type(d["exp"]) is not int or type(d["iat"]) is not int or not 0 < d["exp"] - d["iat"] <= 300:
                raise InvalidIdentity()
            # Keycloak's locally provisioned IDs are UUIDs, not arbitrary URL path segments.
            if str(uuid.UUID(d["sub"])) != d["sub"]:
                raise InvalidIdentity()
            return d["sub"]
        except jwt.PyJWKClientConnectionError:
            raise Unavailable() from None
        except (jwt.PyJWTError, ValueError, TypeError, AttributeError, OverflowError):
            raise InvalidIdentity() from None


class LivePolicy:
    """Read current enabled status and effective client roles for each request.
    No authorization cache. Uses a read-only Keycloak service account.
    """
    def __init__(self, vault, http=None):
        self.vault = vault
        self.http = http or httpx.Client(verify=str(CA), timeout=8, trust_env=False)

    def _roles(self, subject):
        try:
            config = self.vault.get("policy")
            response = self.http.post(ISSUER + "/protocol/openid-connect/token", data={
                "grant_type": "client_credentials", "client_id": POLICY_CLIENT,
                "client_secret": config["client_secret"],
            })
            response.raise_for_status()
            headers = {"Authorization": "Bearer " + response.json()["access_token"]}
            user = self.http.get(ADMIN + "/users/" + subject, headers=headers)
            if user.status_code == 404:
                raise Denied()
            user.raise_for_status()
            if user.json().get("enabled") is not True:
                raise Denied()
            # Resolve stable resource UUID from trusted provisioning, not from request.
            result = self.http.get(ADMIN + "/users/" + subject + "/role-mappings/clients/"
                                   + str(uuid.UUID(config["resource_id"])) + "/composite", headers=headers)
            result.raise_for_status()
            names = {r["name"] for r in result.json() if r.get("clientRole") is True}
            memberships = {}
            for tenant in TENANTS:
                roles = [r for r in ROLES if tenant + "--" + r in names]
                if len(roles) == 1:
                    memberships[tenant] = roles[0]
            return memberships, names
        except Denied:
            raise
        except Exception:
            raise Unavailable() from None

    def memberships(self, subject):
        return self._roles(subject)[0]

    def can_read_pii(self, subject, tenant):
        memberships, names = self._roles(subject)
        return memberships.get(tenant) in ("finance", "executive") and tenant+"--pii-read" in names
