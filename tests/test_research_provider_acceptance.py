"""Run the same Research MCP acceptance command against controlled Providers."""

import asyncio
from concurrent.futures import Future
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

import httpx
import pytest

from electron_test_helpers import PendingBridge
from test_formal_body_handoff import pdf_with_text
from test_research_conference_mcp import (
    PAPER, PDF, TITLE, configured_conference, native_arxiv, official_article,
    official_volume, openalex_conference, works,
)
from test_research_mcp import call, mcp_action, mcp_session, research_read, research_server
from test_research_promotion_mcp import arxiv, crossref, crossref_paper


ROOT = Path(__file__).resolve().parents[1]
EMCEE_DOI = "10.21105/joss.01864"
EMCEE_URL = f"https://joss.theoj.org/papers/{EMCEE_DOI}.pdf"
EMCEE_TITLE = "emcee v3: A Python ensemble sampling toolkit for affine-invariant MCMC"


def run_driver(access, workspace, case):
    return subprocess.run(
        [sys.executable, str(ROOT / "tools/research_provider_acceptance.py"),
         "--case", case, "--mcp-url", access["url"], "--workspace", str(workspace), "--timeout", "15"],
        input=access["token"] + "\n", text=True, capture_output=True, timeout=25, cwd=ROOT,
    )


def test_provider_startup_command_creates_workspace_without_provider_requests(tmp_path):
    requests = []

    def respond(request):
        requests.append(request.url.host)
        raise AssertionError("Startup preflight is offline")

    workspace = tmp_path / "workspace"
    with research_server(tmp_path, respond) as (ui, csrf):
        access = mcp_action(ui, csrf, "enable")
        result = run_driver(access, workspace, "startup")
        assert result.returncode == 0, result.stderr
        evidence = json.loads(result.stdout)
        assert evidence["case"] == "startup"

        async def read_back():
            async with mcp_session(access) as session:
                return await research_read(session, "workspaces")

        observed = asyncio.run(read_back())
        assert observed["repository_id"] == evidence["repository_id"]
        created, = observed["items"]
        assert created["id"] == evidence["workspace_id"]

    assert (workspace / "papers.sqlite").is_file()
    assert requests == []


@pytest.mark.parametrize("case,pdf_url,title", [("hirose", PDF, TITLE), ("emcee", EMCEE_URL, EMCEE_TITLE)],
                         ids=["hirose", "emcee"])
def test_provider_acceptance_command_reads_the_formal_pdf_via_public_mcp(tmp_path, case, pdf_url, title):
    content = pdf_with_text(f"{title}. PMLR. {EMCEE_DOI}")

    def respond(request):
        if request.url.host == "proceedings.mlr.press":
            return official_volume() if request.url.path == "/v300/" else official_article()
        if request.url.host == "api.openalex.org":
            return works(openalex_conference()) if case == "hirose" else works()
        if request.url.host == "export.arxiv.org":
            if case == "hirose":
                return native_arxiv()
            preprint = arxiv(EMCEE_DOI, identifier="1911.07688")
            return httpx.Response(200, text=preprint.text.replace("2024-01-03", "2019-11-18"))
        assert request.url.host == "api.crossref.org"
        if case == "hirose":
            return crossref()
        return crossref(crossref_paper(EMCEE_DOI) | {
            "title": [title], "published": {"date-parts": [[2019, 11, 17]]},
            "link": [{"URL": pdf_url, "content-type": "application/pdf", "content-version": "vor"}],
        })

    class PublicPdf(PendingBridge):
        def execute(self, action, data, progress=None, **kwargs):
            outcome = Future()
            if action != "stream_paper_body":
                outcome.set_result({"kind": "failed", "diagnostic_code": "not-found"})
                return outcome
            assert data["url"] == pdf_url
            if case == "hirose":
                assert data["referer"] == PAPER
            path = Path(data["workspace_root"], data["output"]["temporary"])
            path.write_bytes(content)
            stat = path.stat()
            outcome.set_result(dict(kind="pdf", outcome="stream_complete", pdf_type=True, transfer_complete=True,
                output_file=[stat.st_dev, stat.st_ino], size_bytes=stat.st_size, final_url=pdf_url))
            return outcome

    args = dict(config=configured_conference(tmp_path), provider=("openalex", "pmlr", "arxiv", "crossref"),
                native=PublicPdf())
    with research_server(tmp_path, respond, **args) as (ui, csrf):
        access = mcp_action(ui, csrf, "enable")
        result = run_driver(access, tmp_path / "workspace", case)

    assert result.returncode == 0, result.stderr
    evidence = json.loads(result.stdout)
    assert evidence["sha256"] == sha256(content).hexdigest()
    assert evidence["transport_origin"] == ("https://raw.githubusercontent.com" if case == "hirose"
                                            else "https://joss.theoj.org")
    assert evidence["terminal_status"] == "completed" and evidence["release_state"] == "released"
    assert Path(evidence["original"]).parts[0] == "Documents"
    assert evidence["case"] == case


def test_provider_acceptance_refuses_an_initialized_repository(tmp_path):
    def respond(request):
        raise AssertionError("The acceptance driver should refuse before calling any Provider")

    with research_server(tmp_path, respond) as (ui, csrf):
        access = mcp_action(ui, csrf, "enable")

        async def initialize():
            async with mcp_session(access) as session:
                await call(session, "create_workspace", name="Existing workspace", repository_id=None)

        asyncio.run(initialize())
        result = run_driver(access, tmp_path / "workspace", "emcee")

        async def workspaces():
            async with mcp_session(access) as session:
                result = await research_read(session, "workspaces")
                return [item["name"] for item in result["items"]]

        assert result.returncode == 1
        assert "fresh disposable Repository" in result.stderr
        assert asyncio.run(workspaces()) == ["Existing workspace"]
