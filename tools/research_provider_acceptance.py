"""Check startup and formal Body acquisition through the public Research MCP."""

import argparse
import asyncio
from dataclasses import dataclass
from getpass import getpass
from hashlib import file_digest
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import pymupdf

from allfold.persistence.paper_database import DATABASE_NAME


AISTATS = "S4306419146"
WORK = "W7152366616"


@dataclass(frozen=True)
class Publication:
    arxiv: str
    namespace: str
    identifier: str
    title: str
    published: str
    first_public: str
    version: str
    origin: str
    first_page_marker: str


PUBLICATIONS = {
    "hirose": Publication(
        "2604.07191", "pmlr", "pmlr-v300-hirose26a",
        "Mixture Proportion Estimation and Weakly-supervised Kernel Test for Conditional Independence",
        "2026-08-30", "2026-04-08", "publishedVersion", "https://raw.githubusercontent.com", "PMLR",
    ),
    "emcee": Publication(
        "1911.07688", "doi", "10.21105/joss.01864",
        "emcee v3: A Python ensemble sampling toolkit for affine-invariant MCMC",
        "2019-11-17", "2019-11-17", "vor", "https://joss.theoj.org", "10.21105/joss.01864",
    ),
}


class AcceptanceError(RuntimeError):
    pass


def require(condition, message):
    if not condition:
        raise AcceptanceError(message)


async def call(session, tool, **arguments):
    response = await session.call_tool(f"research_{tool}", arguments)
    require(not response.isError and isinstance(response.structuredContent, dict),
            f"Research MCP {tool} failed")
    return response.structuredContent


async def read(session, scope, **query):
    return await call(session, "read", request={"scope": scope, **query})


async def search(session, target, query, namespace, identifier):
    response = await call(session, "search", target=target, query=query)
    search_id = response["search_id"]
    while True:
        history = (await read(session, "search", **target, search_id=search_id))["search"]
        if history["ended_at"]:
            break
        await asyncio.sleep(0.1)
    require(history["reason"] == "exhausted", f"Search ended with {history['reason']}")
    rows = (await read(session, "current_results", **target, search_id=search_id))["items"]
    identity = {"namespace": namespace, "value": identifier}
    matches = [row for row in rows if row["identity"] == identity and row["staging_id"]]
    require(len(matches) == 1, f"Expected one staged {namespace} candidate")
    return matches[0]["staging_id"]


async def create_workspace(session, name):
    created = await call(session, "create_workspace", name=name, repository_id=None)
    return {"repository_id": created["repository_id"], "workspace_id": created["workspace"]["id"]}


async def check_startup(session, workspace):
    target = await create_workspace(session, "Provider startup smoke")
    observed = await read(session, "workspaces", repository_id=target["repository_id"])
    require(observed["repository_id"] == target["repository_id"]
            and any(row["id"] == target["workspace_id"] for row in observed["items"]),
            "The newly created Research Workspace is missing from Read")
    require((workspace / DATABASE_NAME).is_file(), "The disposable Workspace has no Repository database")
    return dict(case="startup", **target)


async def select_publication(session, case, expected):
    if case == "hirose":
        sources = (await read(session, "configured_sources"))["items"]
        require(any(row["key"] == f"openalex:{AISTATS}" and row["source_type"] == "conference" for row in sources),
                "Configure the AISTATS conference Source in the disposable app")
    target = await create_workspace(session, f"Acceptance {case}")
    if case == "hirose":
        discovered = await search(session, target, {
            "query_type": "keyword", "provider": "openalex", "scope": "conference", "source_ids": [AISTATS],
            "expression": '"Mixture Proportion Estimation" AND "Conditional Independence"', "limit": 5,
        }, "openalex", WORK)
        staged = await search(session, target, {
            "query_type": "exact", "provider": "openalex", "namespace": "openalex", "identifiers": [WORK],
        }, expected.namespace, expected.identifier)
        require(staged == discovered, "Exact Lookup changed the conference candidate's staging identity")
    else:
        staged = await search(session, target, {
            "query_type": "exact", "provider": "arxiv", "namespace": "arxiv", "identifiers": [expected.arxiv],
        }, "arxiv", expected.arxiv)
    selection = await call(session, "screen", target=target,
                           request={"action": "select", "records": [{"staging_id": staged}]})
    selected, = selection["items"]
    require(selected["status"] == "selected" and selected["paper_id"], "Select did not admit the expected Paper")
    return {"repository_id": target["repository_id"], "paper_id": selected["paper_id"]}


async def released_body(session, target):
    while True:
        paper = (await read(session, "paper", **target, fields=["dates", "relations"]))["paper"]
        materials = paper["materials"]
        task = next((item for item in materials["tasks"] if item["kind"] == "body"), None)
        if task and task["release_state"] == "released":
            require(task["terminal_status"] == "completed",
                    f"Body task ended with {task['status']} ({task['reason']})")
            body = next((item for item in materials["items"] if item["kind"] == "body"), None)
            require(body and body["available"] and body["material_id"] == task["material_id"]
                    and UUID(body["original_task_id"]) == UUID(task["task_id"]),
                    "The completed Body task did not supply the current original")
            require(task["operation"] == "download" and task["mode"] == "initial" and task["attempt"] == 1,
                    "Expected the first automatic Body download")
            return paper, body, task
        await asyncio.sleep(0.1)


def normalized(text):
    return "".join(character for character in text.casefold() if character.isalnum())


def inspect_pdf(path, workspace, expected):
    located = Path(path).resolve(strict=True)
    require(located.is_relative_to(workspace / "Documents") and located.is_file(),
            "Locate did not return a file inside the disposable Documents directory")
    with pymupdf.open(located) as pdf:
        require(pdf.is_pdf and pdf.page_count, "Located original is not a readable PDF")
        first_page = normalized(pdf[0].get_text())
        require(normalized(expected.title) in first_page and normalized(expected.first_page_marker) in first_page,
                "Located PDF does not show the expected title and publisher evidence")
        pages = pdf.page_count
    with located.open("rb") as file:
        digest = file_digest(file, "sha256").hexdigest()
    return located.relative_to(workspace).as_posix(), pages, digest


async def exercise(session, args):
    initialized = await session.initialize()
    require(initialized.serverInfo.name == "Allfold Research", "Expected the local Allfold Research MCP")
    workspaces = await read(session, "workspaces")
    require(workspaces["repository_id"] is None and not workspaces["items"],
            "Start with a fresh disposable Repository")
    if args.case == "startup":
        return await check_startup(session, args.workspace)
    expected = PUBLICATIONS[args.case]
    target = await select_publication(session, args.case, expected)
    paper, body, task = await released_body(session, target)
    metadata = paper["metadata"]
    require(paper["summary"]["paper_id"] == target["paper_id"]
            and paper["summary"]["identity"] == {"namespace": expected.namespace, "value": expected.identifier},
            "The selected Paper did not adopt the expected formal identity")
    require(metadata["publication_date"] == expected.published and metadata["first_public_at"] == expected.first_public,
            "Formal publication date or First Public disagrees with the sample")
    require(any(ref["relation"] == "preprint" and ref["namespace"] == "arxiv" and ref["identifier"] == expected.arxiv
                for ref in metadata["version_relations"]), "The original preprint relationship is missing")
    require(body["source_version"] == expected.version, "The current Body lacks the expected version")
    # Body provenance reports the transport origin. Locate verifies the persisted file.
    source = urlsplit(body["source_url"] or "")
    transport_origin = f"{source.scheme}://{source.netloc}"
    require(transport_origin == expected.origin, "The current Body has an unexpected transport origin")
    located = await call(session, "locate_material", target=target, material_id=body["material_id"])
    require(located["status"] == "available", "The current original could not be located")
    require(UUID(located["original_task_id"]) == UUID(task["task_id"]) and located["source_version"] == expected.version,
            "Locate returned a different original or version")
    original, pages, digest = inspect_pdf(located["path"], args.workspace, expected)
    return dict(case=args.case, **target, publication=expected.identifier, material_id=body["material_id"],
                task_id=task["task_id"], attempt=task["attempt"], terminal_status=task["terminal_status"],
                release_state=task["release_state"], source_version=body["source_version"],
                transport_origin=transport_origin, publication_date=metadata["publication_date"],
                first_public=metadata["first_public_at"], original=original, pages=pages, sha256=digest)


async def run(args, token):
    async with asyncio.timeout(args.timeout), httpx.AsyncClient(
        headers={"Authorization": f"Bearer {token}"}, trust_env=False, timeout=15,
    ) as http:
        async with streamable_http_client(args.mcp_url, http_client=http) as (receive, send, _):
            async with ClientSession(receive, send) as session:
                return await exercise(session, args)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=("startup", *PUBLICATIONS), required=True)
    parser.add_argument("--mcp-url", required=True, help="Loopback Research MCP URL from the disposable app")
    parser.add_argument("--workspace", required=True, type=Path, help="The disposable app's Workspace directory")
    parser.add_argument("--timeout", type=int, default=120, help="Acceptance deadline in seconds")
    args = parser.parse_args()
    url = urlsplit(args.mcp_url)
    if (url.scheme != "http" or url.hostname != "127.0.0.1" or url.path != "/mcp"
            or url.username is not None or url.query or url.fragment):
        parser.error("Use the disposable app's http://127.0.0.1:<port>/mcp URL")
    if args.timeout < 1:
        parser.error("--timeout must be positive")
    args.workspace = args.workspace.resolve()
    token = getpass("Disposable Research MCP token: ") if sys.stdin.isatty() else sys.stdin.readline().strip()
    if not token:
        parser.error("Supply the disposable Research MCP token on stdin")
    try:
        evidence = asyncio.run(run(args, token))
    except Exception as error:
        while isinstance(error, BaseExceptionGroup):
            error = error.exceptions[0]
        message = str(error) if isinstance(error, AcceptanceError) else type(error).__name__
        print(f"{args.case} acceptance failed: {message}", file=sys.stderr)
        return 1
    print(json.dumps(evidence))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
