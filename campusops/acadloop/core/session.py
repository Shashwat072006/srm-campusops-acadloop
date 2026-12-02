"""
AcadLoop — SessionHandler for Academia login + cookie management.
Handles captcha-based login to academia.srmist.edu.in.
"""
import re
import httpx
from urllib.parse import urljoin

from acadloop.core.config import BASE_URL

LOGIN_URL = urljoin(BASE_URL, "/index.jsp")
AUTH_URL  = urljoin(BASE_URL, "/AuthenticationServlet")
CAPTCHA_URL = urljoin(BASE_URL, "/captchaImage")

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

_shared_transport = httpx.AsyncHTTPTransport(
    retries=2,
    limits=httpx.Limits(max_keepalive_connections=20, max_connections=100),
)


class SessionHandler:
    """Manages an httpx async client session for academia.srmist.edu.in."""

    def __init__(self, cookies: dict | None = None):
        self.client = httpx.AsyncClient(
            transport=_shared_transport,
            headers=_HEADERS,
            follow_redirects=True,
            timeout=30.0,
        )
        if cookies:
            self.client.cookies.update(cookies)
        self._cdigest: str | None = None

    async def _load_captcha_digest(self) -> str | None:
        """Fetch the login page and extract the captcha digest token."""
        try:
            r = await self.client.get(LOGIN_URL)
            m = re.search(r'name=["\']cdigest["\'][^>]*value=["\']([^"\']+)["\']', r.text)
            if not m:
                m = re.search(r'cdigest["\']?\s*[:=]\s*["\']([^"\']+)["\']', r.text)
            return m.group(1) if m else None
        except Exception:
            return None

    async def login(
        self,
        username: str,
        password: str,
        captcha: str | None = None,
        cdigest: str | None = None,
    ) -> None:
        """
        Authenticate with academia.srmist.edu.in.
        Raises RuntimeError on failure.
        """
        digest = cdigest or self._cdigest or await self._load_captcha_digest()

        payload = {
            "username": username,
            "passwd": password,
            "captcha": captcha or "",
            "cdigest": digest or "",
            "remember_me": "0",
        }
        try:
            r = await self.client.post(AUTH_URL, data=payload)
            body = r.text.lower()

            if "concurrent" in body and "terminate" in body:
                return  # concurrent session — old session was terminated, this one is fresh

            if "invalid" in body or "wrong" in body or "incorrect" in body:
                raise RuntimeError("Invalid credentials — check your username/password.")

            if "captcha" in body and ("required" in body or "wrong" in body):
                raise RuntimeError(
                    '{"type":"CAPTCHA_REQUIRED","message":"Captcha required or wrong."}'
                )

            # If redirected back to login, credentials were wrong
            if "index.jsp" in str(r.url) and "auth" not in str(r.url).lower():
                raise RuntimeError("Invalid credentials — redirected back to login.")

        except RuntimeError:
            raise
        except Exception as e:
            raise RuntimeError(f"Academia login failed: {e}") from e
