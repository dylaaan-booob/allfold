# Allfold repository work

Allfold is an Electron-managed Python application with a Web UI. Keep changes within the requested behavior and preserve unrelated edits and real user data.

## Read by task

- User behavior or supported operations: read [README](README.md).
- Module ownership, source moves or cross-runtime changes: read [architecture](docs/architecture.md).
- Setup, dependencies, builds, tests or CI: read [development](docs/development.md) and the actual scripts being changed.
- Persistence, paths, IPC, browser authority, cancellation or native saving: read [safety](docs/safety.md), then its linked implementation and relevant tests.
- Third-party code, assets or redistribution: read [third-party sources](docs/third-party.md) and the affected module's notices.
- Version or release configuration: read [release preparation](docs/release.md).

## Working requirements

- Library, Registry and Research Scope manage followed journals. Preserve shared Paper source bibliography and independent date evidence. Use [Paper storage](docs/paper-library.md) for shared identity, membership and material ownership.

- Use isolated test files and transports. Preserve local configuration, credentials, Workspace, covers and Zotero data unless the user explicitly authorizes their modification.
- Keep official vendor sources pristine. Adapt in host code; generate UI through its build script. The retired Translator Runtime is not a build input.
- For changed behavior, update callers and focused safety checks. Select local checks by changed behavior using [development](docs/development.md#checks); full offline commands remain available. Distinguish source/build evidence from rendered UI and real-site/system PDF acceptance. Browser control requires task-specific user consent.
- Include source, necessary helpers and non-sensitive fixtures; keep generated resources, environments, local data, credentials and reports out of public candidates.
- Keep dependency pins and product scope unless their change is authorized. Repository initialization, commits, push, tags, publishing and deployment require explicit authorization for the action; existing authorization remains valid within its scope.

## Agent skills

Use `mattpocock-skills` as the default engineering workflow. Select the steps needed for the requested result; supporting skills do not add separate approval gates or replace that workflow. Reuse settled requirements and existing test interfaces, and include uncommitted work when reviewing the current change. Local implementation and validation do not require a commit or an issue first; external actions still follow the authorization requirements above.

### Issue tracker

Use GitHub Issues for adopted specs and tickets that need persistent tracking. Small, well-defined changes can proceed from the user's request without creating an issue. See docs/agents/issue-tracker.md for tracker operations and their authorization boundary.

### Triage labels

Use the default five triage labels. See docs/agents/triage-labels.md.
