"""render.yaml stays on free plans and its cross-origin settings agree (no Render access needed)."""
from pathlib import Path

import pytest
import yaml

BLUEPRINT = Path(__file__).resolve().parents[2] / "render.yaml"


@pytest.fixture(scope="module")
def bp():
    return yaml.safe_load(BLUEPRINT.read_text(encoding="utf-8"))


def service(bp, name):
    return next(s for s in bp["services"] if s["name"] == name)


def env(svc):
    return {e["key"]: e for e in svc.get("envVars", [])}


def test_every_resource_is_free_and_nothing_paid_is_declared(bp):
    assert [d["plan"] for d in bp["databases"]] == ["free"]
    api, web = service(bp, "flood-api"), service(bp, "flood-web")
    assert api["plan"] == "free" and web["runtime"] == "static"  # static sites have no plan
    assert {s["type"] for s in bp["services"]} == {"web"}  # no pserv, worker, keyvalue/redis
    assert all("disk" not in s for s in bp["services"])
    assert api["numInstances"] == 1


def test_api_settings_for_the_free_tier(bp):
    e = env(service(bp, "flood-api"))
    assert e["REDIS_URL"]["value"] == ""
    assert e["SPOOL_PATH"]["value"].startswith("/data/spool/")
    assert e["FULL_RECALC_INTERVAL_SECONDS"]["value"] == "1800"
    assert e["TRUSTED_PROXY_HOPS"]["value"] == "1"
    assert "FORWARDED_ALLOW_IPS" not in e  # "*" would trust client-set X-Forwarded-For
    assert e["APP_MODE"]["value"] == "demo" and e["APP_ENV"]["value"] != "production"
    assert e["DATABASE_URL"]["fromDatabase"] == {"name": "flood-db", "property": "connectionString"}


def test_secrets_are_generated_or_prompted_never_written_down(bp):
    e = env(service(bp, "flood-api"))
    assert e["JWT_SECRET"] == {"key": "JWT_SECRET", "generateValue": True}
    for key in ("BOOTSTRAP_ADMIN_EMAIL", "BOOTSTRAP_ADMIN_PASSWORD"):
        assert e[key] == {"key": key, "sync": False}


def test_cross_origin_settings_agree(bp):
    api_url = env(service(bp, "flood-web"))["VITE_API_BASE_URL"]["value"]
    cors = env(service(bp, "flood-api"))["CORS_ORIGINS"]["value"]
    headers = {h["name"]: h["value"] for h in service(bp, "flood-web")["headers"]}
    csp = dict(part.strip().split(" ", 1) for part in headers["Content-Security-Policy"].split(";"))
    assert api_url == "https://flood-api.onrender.com"
    assert cors == "https://flood-web.onrender.com"
    assert api_url in csp["connect-src"].split()
    assert csp["script-src"] == "'self'" and csp["frame-ancestors"] == "'none'"


def test_static_site_serves_the_spa_and_refuses_to_build_without_an_api_url(bp):
    web = service(bp, "flood-web")
    assert {"type": "rewrite", "source": "/*", "destination": "/index.html"} in web["routes"]
    assert web["buildCommand"].startswith('test -n "$VITE_API_BASE_URL"')
    assert web["staticPublishPath"] == "./dist" and web["rootDir"] == "frontend"
