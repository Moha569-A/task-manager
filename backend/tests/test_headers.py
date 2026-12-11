"""HTTP security headers (bug M3).

Browsers ignore `frame-ancestors` when it arrives via a <meta> CSP tag, so
clickjacking protection only exists if the policy is sent as a response
header. /docs and /redoc are deliberately exempt: Swagger UI loads scripts
from a CDN and a strict CSP would break it.
"""


def test_spa_gets_csp_header_with_frame_ancestors(client):
    res = client.get("/")
    assert res.status_code == 200
    csp = res.headers.get("content-security-policy", "")
    assert "frame-ancestors 'none'" in csp
    assert "default-src 'self'" in csp
    assert res.headers.get("x-content-type-options") == "nosniff"


def test_static_asset_gets_security_headers(client):
    res = client.get("/css/styles.css")
    assert res.status_code == 200
    assert res.headers.get("x-content-type-options") == "nosniff"
    assert "frame-ancestors 'none'" in res.headers.get("content-security-policy", "")


def test_api_and_docs_exempt_from_spa_csp(client):
    for path in ("/api/health", "/docs", "/openapi.json"):
        res = client.get(path)
        assert "content-security-policy" not in res.headers, path
        # nosniff is harmless everywhere and still applied:
        assert res.headers.get("x-content-type-options") == "nosniff", path


def test_docs_urls_hidden_only_in_production():
    """L7: /docs, /redoc and /openapi.json must be off in production
    (don't advertise the API surface), on everywhere else."""
    from backend.app.main import _docs_urls

    assert _docs_urls("production") == {"docs_url": None, "redoc_url": None, "openapi_url": None}
    assert _docs_urls("development") == {}
    assert _docs_urls("") == {}
