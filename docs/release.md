# Release preparation

## Current delivery

The repository supplies source and a reproducible preparation entry. There is no configured desktop installer build, signing/notarization job or automatic release workflow. Resource builds generate UI; they do not generate an installer. README reserves the future macOS app download entry.

## Source candidate checks

1. Keep project version fields in `pyproject.toml`, the project entry of `uv.lock`, `electron/package.json` and its lockfile consistent. A project version change does not imply a dependency or upstream revision upgrade.
2. Verify candidate files exclude local YAML, API keys, `.allfold/` user-state and SQLite sidecars, Repository files, covers, Obsidian state, private source lists, environments, vendor/Runtime, generated UI and reports. Include the public template, [Research Scope example](../examples/research-scope.md), frozen public OpenAlex build inputs, Registry release manifest and CC0 license, read-only Source Registry and CARSI catalog SQLite files, test sources and necessary non-sensitive fixtures. The example Markdown is available for explicit import.
3. Run the [development checks](development.md#checks), including setup in a clean candidate copy. Inspect the actual CI result after a push; local checks are separate evidence.
4. Check document/resource links, source pins, license scope and corresponding-source availability using [third-party sources](third-party.md).
5. Record manual verification and unverified workflows accurately. Do not infer website, actual-PDF acceptance from source tests or parent acceptance alone.

## Before distributing a packaged app

Define and validate the installer build, bundled Python/UI content, platform support and signed/notarized artifact. Deliver applicable corresponding source and dependency notices, including the locked PDF conversion components and their native libraries and model assets. Verify the installed artifact with isolated local state and exercise Layout conversion. Signing credentials belong in an approved secret channel, not repository files. [Document Processing dependencies](third-party.md#document-processing-dependencies).

Repository creation, commits, tags, publishing and credentials require explicit authorization covering those actions. This document does not configure or authorize a release.

A clean source setup installs locked dependencies and builds UI without fetching
translation-only vendor repositories. Existing vendor/Runtime/user data stay
excluded from public candidates and are not deleted by setup. Preserve notices
for retained Browser/Document/Prepare and Cloudflare adaptations.

Public Download and local body operations are connected; their controlled
fixtures and historical live samples do not establish packaged-app or universal
publisher/institution acceptance. See [body download limits](body-downloads.md#projection-restart-and-evidence).
