from uuid import UUID

from fastapi.testclient import TestClient

from allfold.models import ExternalIds
from allfold.persistence.paper_models import PaperMetadata
from allfold.persistence.paper_repository import PaperRepository
from allfold.web.app import create_app
from allfold.web.business_state import CONTEXT_HEADER
from electron_test_helpers import OfflineBridge
from test_web_app import write_valid_config


def test_workspace_lifecycle_projects_membership_separately_from_shared_papers(tmp_path):
    config, path = write_valid_config(tmp_path)
    app = create_app(config, electron_bridge=OfflineBridge())
    with TestClient(app, base_url="http://localhost") as client:
        base = "/api/research/workspaces"
        catalog = client.get(base)
        client.headers[CONTEXT_HEADER] = catalog.headers[CONTEXT_HEADER]
        empty = catalog.json()
        assert empty == {"repository_id": None, "revision": 0, "workspaces": []}
        assert not path.exists()
        unbound = {"csrf_token": app.state.csrf_token, "repository_id": None}
        response = client.post(base, json={**unbound, "name": "Methods"})
        assert response.status_code == 200
        first = response.json()["workspace"]
        bound = {**unbound, "repository_id": response.json()["repository_id"]}
        other = client.post(base, json={**bound, "name": "Applications"}).json()["workspace"]
        lookup = {"repository_id": bound["repository_id"]}
        with PaperRepository.open(path) as repository:
            shared = repository.admit_paper(UUID(first["id"]), direct_ids=ExternalIds(doi="10.5555/shared"),
                                            metadata=PaperMetadata(title="Shared methods")).paper

        assert client.get(f"{base}/{first['id']}", params=lookup).json()["paper_ids"] == [str(shared.id)]
        assert client.get(f"{base}/{other['id']}", params=lookup).json()["paper_ids"] == []
        assert [p["id"] for p in client.get("/api/ui/workspace").json()["papers"]] == [str(shared.id)]
        assert client.post(f"{base}/{first['id']}/delete", json=bound).status_code == 422
        assert client.get(f"{base}/{first['id']}", params=lookup).json()["workspace"] == first
        removed = client.post(f"{base}/{first['id']}/remove", json=bound).json()["workspace"]
        assert removed["removed_at"]
        assert client.get(f"{base}/{first['id']}", params=lookup).json()["paper_ids"] == [str(shared.id)]
        assert client.post(f"{base}/{first['id']}/rename", json={**bound, "name": "Revised"}).status_code == 409
        restored = client.post(f"{base}/{first['id']}/restore", json=bound).json()["workspace"]
        assert restored == first
        assert client.get("/api/ui/library").status_code == 200
