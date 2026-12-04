from electron_test_helpers import OfflineBridge
"""Web startup and host-safety checks for the four-page UI."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import allfold.web.app as web_app
from allfold.web.app import create_app
from allfold.config import JournalConfig
from settings_api_helpers import REGISTRY_FIXTURE, registry, seed_library


def write_valid_config(tmp_path: Path) -> tuple[Path, Path]:
    config_path = tmp_path / "monitor.yaml"
    config_path.write_text(
        f"""name: Web Monitor
journal_registry: {REGISTRY_FIXTURE}
keyword_expression: causal
output_dir: workspace
from_month: 2026-01\nto_month: 2026-01
log_level: INFO
""",
        encoding="utf-8",
    )
    registry(tmp_path)
    seed_library(config_path, JournalConfig(name="Biometrics", issn="0006-341X"))
    return config_path, tmp_path / "workspace"


@pytest.mark.parametrize(
    "host",
    ("localhost", "localhost:8000", "127.0.0.1", "127.0.0.1:8000"),
)
def test_local_hosts_are_accepted(tmp_path: Path, host: str) -> None:
    app = create_app(tmp_path / "missing.yaml", electron_bridge=OfflineBridge())

    with TestClient(app, base_url="http://localhost") as client:
        response = client.get("/", headers={"host": host})

    assert response.status_code == 200


def test_ui_entry_and_unversioned_assets(tmp_path):
    app = create_app(tmp_path / "missing.yaml", electron_bridge=OfflineBridge())
    with TestClient(app, base_url="http://localhost") as client:
        page = client.get("/")
        assert page.status_code == 200 and '<base href="/static/ui/">' in page.text
        assert page.headers["cache-control"] == "no-store"
        for asset in ("appearance.js", "workspace-list-app.js", "workspace-list.css"):
            response = client.get(f"/static/ui/{asset}")
            assert response.status_code == 200
            assert response.headers["cache-control"] == "no-cache"
        assert client.get("/ui-next", follow_redirects=False).status_code == 404


def test_external_host_is_rejected(tmp_path: Path) -> None:
    app = create_app(tmp_path / "missing.yaml", electron_bridge=OfflineBridge())

    with TestClient(app, base_url="http://localhost") as client:
        response = client.get("/", headers={"host": "external.example"})

    assert response.status_code == 400


def test_no_broad_cors_is_enabled(tmp_path: Path) -> None:
    app = create_app(tmp_path / "missing.yaml", electron_bridge=OfflineBridge())

    with TestClient(app, base_url="http://localhost") as client:
        response = client.options(
            "/",
            headers={
                "host": "localhost",
                "origin": "https://external.example",
                "access-control-request-method": "GET",
            },
        )

    assert "access-control-allow-origin" not in response.headers


def test_business_subscription_bootstraps_without_workspace_or_native_connection(tmp_path):
    from fastapi import WebSocketDisconnect

    app = create_app(tmp_path / "missing.yaml", electron_bridge=OfflineBridge(),
                     diagnostics_root=tmp_path / "diagnostics")
    origin = "http://127.0.0.1:18767"
    endpoint = "ws://127.0.0.1:18767/api/business/ws"
    with TestClient(app, base_url=origin) as client:
        bootstrap = client.get("/api/business/bootstrap")
        assert bootstrap.status_code == 200
        assert bootstrap.headers["cache-control"] == "no-store"
        assert set(bootstrap.json()) == {"token"}
        token = bootstrap.json()["token"]
        for headers in ({}, {"origin": "null"}, {"origin": "https://127.0.0.1:18767"},
                        {"origin": "http://127.0.0.1:18768"},
                        {"origin": origin, "host": "127.0.0.1:18768"}):
            with pytest.raises(WebSocketDisconnect) as refused:
                with client.websocket_connect(endpoint, headers=headers):
                    pytest.fail("Invalid origin/authority upgraded")
            assert refused.value.code == 1008
        assert client.get("/api/business/bootstrap", headers={"origin": "https://example.com"}).status_code == 403
        for frame in ('{"type":"auth","token":"bad"}', "x" * 1024,
                      '{"type":"cancel","token":"' + token + '"}'):
            with client.websocket_connect(endpoint, headers={"origin": origin}) as socket:
                socket.send_text(frame)
                with pytest.raises(WebSocketDisconnect) as refused:
                    socket.receive_json()
                assert refused.value.code == 1008

        with client.websocket_connect(endpoint, headers={"origin": origin}) as first:
            first.send_json({"type": "auth", "token": token})
            ready = first.receive_json()
            assert ready["type"] == "ready"
            history = client.get("/api/history")
            assert history.headers["x-allfold-state-context"] == f'{ready["stream"]}.{ready["context"]}'
            with client.websocket_connect(endpoint, headers={"origin": origin}) as second:
                second.send_json({"type": "auth", "token": token})
                assert second.receive_json() == ready

                # History is produced by the actual state owner, outside any HTTP command.
                assert app.state.diagnostics.begin("covers", "arc04-test")
                for socket in (first, second):
                    changed = socket.receive_json()
                    assert changed["type"] == "changed"
                    assert changed["stream"] == ready["stream"]
                    assert changed["context"] == ready["context"]
                    assert changed["sequence"] > ready["sequence"]
                    assert changed["changes"] == [{"domain": "history"}]
                assert client.get("/api/history").json()["records"][0]["task_id"] == "arc04-test"
                second.send_json({"type": "read", "domain": "history"})
                with pytest.raises(WebSocketDisconnect) as refused:
                    second.receive_json()
                assert refused.value.code == 1008
            assert app.state.diagnostics.finish("arc04-test", "completed")
            assert first.receive_json()["changes"] == [{"domain": "history"}]


def test_retired_monitor_run_has_no_http_execution_route(tmp_path):
    config_path, workspace_path = write_valid_config(tmp_path)
    app = create_app(config_path, electron_bridge=OfflineBridge(),
                     diagnostics_root=tmp_path / "diagnostics")
    with TestClient(app, base_url="http://127.0.0.1:18767") as client:
        token = client.get("/api/business/bootstrap").json()["token"]
        assert client.get("/api/ui/run").status_code == 404
        for endpoint in ("/api/ui/run", "/api/ui/run/cancel", "/api/ui/run-expression"):
            response = client.post(endpoint, json={"csrf_token": token})
            assert response.status_code == 404
        assert client.get("/api/login/state").status_code == 200
        assert client.get("/api/ui/library").status_code == 200
        assert client.get("/api/ui/settings").status_code == 200
    assert not (workspace_path / "papers.sqlite").exists()


def test_retired_monitor_inputs_do_not_block_settings_or_library(tmp_path):
    config_path, workspace_path = write_valid_config(tmp_path)
    text = config_path.read_text()
    config_path.write_text(text.replace("keyword_expression: causal", "keyword_expression: 'not valid ['")
        .replace("from_month: 2026-01", "from_month: ignored") + "enabled_providers: [retired]\n")
    app = create_app(config_path, electron_bridge=OfflineBridge(),
                     diagnostics_root=tmp_path / "diagnostics")
    with TestClient(app, base_url="http://127.0.0.1:18767") as client:
        settings = client.get("/api/ui/settings").json()
        form = settings["values"]
        assert settings["issues"] == []
        assert all(key not in form for key in ("keyword_expression", "from_month", "to_month", "enabled_providers"))
        assert client.get("/api/ui/library").json()["library"]["journals"][0]["name"] == "Biometrics"
        assert client.get("/api/login/state").status_code == 200
    assert not (workspace_path / "papers.sqlite").exists()
