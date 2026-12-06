"""Doc-promises of docs/fault-catalog.md: it must describe the service as it runs."""

import re
import tomllib
from pathlib import Path

from starlette.routing import Match

from faultline.app import app

REPO_ROOT = Path(__file__).resolve().parent.parent
CATALOG = (REPO_ROOT / "docs" / "fault-catalog.md").read_text()

# These two cannot run inside the test process: one never answers, one exits.
NOT_CALLED = {"/simulate/hang", "/simulate/crash"}


def _documented_calls() -> list[tuple[str, str]]:
    """Every `METHOD /path` code span in the catalog."""
    return re.findall(r"`(GET|POST) (/[^`\s]*)`", CATALOG)


def _documented_samples() -> set[str]:
    """Every `name{labels}` code span in the catalog."""
    return set(re.findall(r"`([a-z_]+\{[^`]+\})`", CATALOG))


def _section(number: int) -> str:
    return re.search(rf"^## {number}\. .*?(?=^## |\Z)", CATALOG, flags=re.M | re.S).group(0)


def test_catalog_names_the_image_of_this_version():
    version = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text())["project"]["version"]
    images = set(re.findall(r"ghcr\.io/[\w./-]+:[\w.]+", CATALOG))
    assert images == {f"ghcr.io/lyudmylan/faultline:{version}"}
    assert f"/blob/v{version}/docs/fault-catalog.md" in CATALOG


def test_catalog_measurement_table_matches_metrics_output(client):
    documented = set(re.findall(r"^\| `(\w+)` \| (\w+) \|", _section(2), flags=re.M))
    live = set(re.findall(r"^# TYPE (\w+) (\w+)$", client.get("/metrics").text, flags=re.M))
    assert documented == live


def test_catalog_calls_are_real_routes():
    calls = _documented_calls()
    assert calls, "the catalog should document HTTP calls"
    for method, target in calls:
        scope = {"type": "http", "method": method, "path": target.split("?")[0]}
        assert any(route.matches(scope)[0] is Match.FULL for route in app.router.routes), (
            f"the catalog references a nonexistent route: {method} {target}"
        )


def test_catalog_samples_appear_after_the_documented_calls(client):
    samples = _documented_samples()
    assert samples, "the catalog should document metric samples"

    client.post("/chaos/enable", json={"failure_rate": 1})
    client.get("/products/1")
    assert "faultline_chaos_enabled 1" in client.get("/metrics").text
    client.post("/chaos/disable")

    for method, target in _documented_calls():
        path = target.split("?")[0]
        if path in NOT_CALLED or path.startswith("/chaos"):
            continue
        if path == "/simulate/flaky":
            target = "/simulate/flaky?rate=1"
        elif path == "/simulate/slow":
            target = "/simulate/slow?seconds=0"
        elif path == "/simulate/memory":
            target = "/simulate/memory?mb=1"
        elif path == "/simulate/cpu":
            target = "/simulate/cpu?seconds=0"
        body = {"product_id": 4, "quantity": 1} if path == "/orders" else None
        client.request(method, target, json=body)

    metrics_text = client.get("/metrics").text
    exposed = {line.rsplit(" ", 1)[0] for line in metrics_text.splitlines()}
    missing = samples - exposed
    assert not missing, f"the catalog documents samples that /metrics does not expose: {missing}"
