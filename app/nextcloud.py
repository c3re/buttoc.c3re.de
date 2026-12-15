"""Upload in eine öffentliche Nextcloud-Freigabe per WebDAV (public.php/webdav)."""

import re
import urllib.parse

import httpx

from .names import candidates


class UploadError(Exception):
    pass


def parse_share_url(share_url: str) -> tuple[str, str]:
    """https://cloud.example.org/s/TOKEN -> ("https://cloud.example.org", "TOKEN")."""
    m = re.match(r"^(https://[^/]+(?:/[^?#]*?)?)/(?:index\.php/)?s/([A-Za-z0-9]+)/?$", share_url.strip())
    if not m:
        raise ValueError("NC_SHARE_URL muss die Form https://host/s/TOKEN haben")
    return m.group(1), m.group(2)


class ShareClient:
    def __init__(self, share_url: str, password: str = "", timeout: float = 120.0,
                 client: httpx.Client | None = None):
        base, self.token = parse_share_url(share_url)
        self.dav = f"{base}/public.php/webdav"
        self._auth = (self.token, password or "")
        self._client = client or httpx.Client(timeout=timeout, headers={"User-Agent": "buttoc/1.0"})

    def _url(self, filename: str) -> str:
        return f"{self.dav}/{urllib.parse.quote(filename, safe='')}"

    def upload_unique(self, stem: str, data: bytes) -> str:
        """Legt stem.png an; ist der Name belegt, stem-2.png usw. Überschreibt nie."""
        for name in candidates(stem):
            try:
                r = self._client.put(
                    self._url(name), content=data, auth=self._auth,
                    headers={"If-None-Match": "*", "Content-Type": "image/png"},
                )
            except httpx.HTTPError as exc:
                raise UploadError(f"Netzwerkfehler: {type(exc).__name__}") from None
            if r.status_code in (200, 201, 204):
                return name
            if r.status_code == 412:
                continue
            raise UploadError(f"Nextcloud antwortet HTTP {r.status_code}")
        raise UploadError("Kein freier Dateiname gefunden")

    def ping(self) -> bool:
        try:
            r = self._client.request("PROPFIND", self.dav + "/", auth=self._auth, headers={"Depth": "0"})
            return r.status_code == 207
        except httpx.HTTPError:
            return False

    def delete(self, filename: str) -> bool:
        """Löscht eine Datei der Freigabe; True auch wenn sie schon weg war."""
        try:
            r = self._client.delete(self._url(filename), auth=self._auth)
        except httpx.HTTPError as exc:
            raise UploadError(f"Netzwerkfehler: {type(exc).__name__}") from None
        if r.status_code in (200, 204, 404):
            return True
        raise UploadError(f"Nextcloud antwortet HTTP {r.status_code}")
