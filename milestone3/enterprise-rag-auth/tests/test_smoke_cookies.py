"""Verify the HTTP test client mimics the browser localhost Secure-cookie rule."""
import unittest
from http.cookiejar import Cookie, CookieJar
from scripts.keycloak_smoke import localhost_cookie_header


class CookieTests(unittest.TestCase):
    def test_localhost_secure_cookie_only_for_matching_path(self):
        jar = CookieJar()
        for name, path in (("AUTH_SESSION_ID", "/realms/enterprise-rag/"),
                           ("UNRELATED", "/other/")):
            jar.set_cookie(Cookie(0, name, "synthetic", None, False,
                                  "localhost.local", False, False,
                                  path, True, True, None, True,
                                  None, None, {}, False))
        header = localhost_cookie_header(jar, "http://localhost:8080/realms/enterprise-rag/login-actions/authenticate")
        self.assertIn("AUTH_SESSION_ID=synthetic", header)
        self.assertNotIn("UNRELATED", header)

    def test_never_send_cookies_to_external_origin(self):
        with self.assertRaises(RuntimeError):
            localhost_cookie_header(CookieJar(), "http://other.example/collect")


if __name__ == "__main__":
    unittest.main()
