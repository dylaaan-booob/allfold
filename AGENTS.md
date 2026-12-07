# Allfold repository work

Allfold is a local-first research application with an
Electron host, Python application and Web UI.

## Project context

- Product behavior: [README](README.md).
- Architecture, module ownership and runtime contracts:
  [architecture](docs/architecture.md).
- Paper identity, membership and material ownership:
  [Paper storage](docs/paper-library.md).
- Persistence, data protection, IPC, access authority
  and resource settlement: [safety](docs/safety.md).
- Setup, dependencies, builds, tests and CI:
  [development](docs/development.md).
- Third-party sources, adaptations and licenses:
  [third-party sources](docs/third-party.md).
- Release and distribution:
  [release preparation](docs/release.md).

## Project constraints

- Preserve applicable product and safety contracts.
  Update architecture and technical documentation as
  implementation evolves.
- Preserve actual Paper source associations and
  independent date evidence.
- Use isolated configuration, databases, files and
  profiles for testing. Protect real user data,
  credentials and existing access sessions.
- Maintain reproducible dependency installation and
  build resources from their authoritative sources.
- Select verification according to the affected
  contracts and the development guide.

## Agent skills

### Issue tracker

Issues and specs live in GitHub Issues.
See `docs/agents/issue-tracker.md`.

### Triage labels

Use the default five triage labels.
See `docs/agents/triage-labels.md`.

### Domain docs

Single-context.
See `docs/agents/domain.md`.
