# Research scope and Services

Each configuration keeps its own Library of followed Journals, order, Groups, Labels, Access Services and default Service assignments in SQLite. Sharing a Markdown file adds a research scope to the receiving configuration; it does not replace that configuration or change another configuration.

## Identify and import Journals

Choose **Import Research Scope**, select a UTF-8 Markdown file, review its Preview, then explicitly confirm the rows to add. Preview compares the supplied name and checksum-valid identifiers with the full set of matching Sources. A verified alias and its original identifier columns, including an eISSN alone, can be preserved in the saved Journal. When several unknown-role numbers belong to a Source, choose a single generic ISSN. Shared names and numbers can require an explicit choice. Sources without an identifier remain visible for disambiguation. Names that cannot be represented in a Scope cell require a verified, representable name.

Directory errors and unresolved local candidates remain visible. A successful local miss permits the explicit online lookup. The followed scope includes the saved ISSN/eISSN. Selecting one number can omit works indexed under another. OpenAlex can group historical and current journals in a Source and return works from both periods.

Existing Journals are skipped by default, including their Group, Labels and default Service. New registry entries and Journals retain their source order after existing entries. Preview identifies duplicates, identity conflicts, verified Services, Services requiring attention, GOKB outcomes and Unresolved rows. Resolve unsaved Settings before confirmation; stale revisions require a fresh Preview.

## Choose a Service

CARSI Service names must match the bundled CARSI catalog's `production` exactly. A shared file's `svc_...` identifiers are local to its author and are never treated as portable identities. Import reuses the receiving configuration's matching Service or creates a new local identity. An explicit Journal → CARSI choice, such as INFORMS Journal on Computing → EBSCO, does not require GOKB to prove that access relationship.

Manual Services use a user-supplied public HTTP(S) URL and do not enter automatic CARSI authentication. Missing or invalid URLs require attention; Allfold does not invent an institutional login URL. A Journal may remain Unresolved.

For Journals without a supplied valid Service, the Import Preview offers optional GOKB resolution. It follows all Current TIPP pages and retains the associated Journal UUIDs, Platforms, Packages and candidate products. Multiple GOKB identities or CARSI products remain visible for a Journal-level choice. A unique reliable candidate may fill an empty default. Existing Journal associations and explicit choices take precedence. Confirm saves the verified Preview.

In a saved Journal's Service dialog, **Discover GOKB** queries current evidence.
A unique reliable candidate is selected in the CARSI picker. Save it with
**Save CARSI**, or choose another product. A failed query reports an error
distinct from an empty result, and the picker remains available.
The globally followed journal scope uses saved ISSNs and eISSNs. A Paper's
actual source comes from its own bibliography and source evidence. Unfollowing
a Journal leaves its Access Service association available to Papers with
matching source identifiers. See [GOKB contract](gokb-api.md).

## Export and backup

**Export User Data** generates Markdown from the current configuration's saved SQLite scope. It includes all Journals, their order, Groups, Labels, Services and assignments, including independent Services such as Web of Science. It excludes credentials, institution passwords, API keys, sessions, Workspace papers, Zotero data, and Registry data.

Source preferences for arXiv, bioRxiv, medRxiv and OpenAlex identities without
an explicit Journal ISSN scope stay in the local configuration. Confirming a
Markdown import preserves those preferences.

For backup at the same configuration paths, preserve the private `.allfold/` directory along with YAML and other user data. For transfer to another location or configuration, export and import Markdown. Renaming a configuration changes its canonical scope identity.

A new Library starts empty. To try the format below, import the [example Research Scope](../examples/research-scope.md) through Preview and Confirm.

## Markdown formats

For a name-only list, use bullets. A heading is optional:

```markdown
# Research Scope

- Biometrics
- Annals of Applied Statistics
```

For identifiers, assignments or a supplied Service, use a table. Column order is flexible; optional columns may be omitted. Recognized Journal columns are `Journal` (also `Name` or `Title`), `ISSN`, `eISSN`, `Group`, `Label` (also `Labels`), `Service`, `Access URL` and `Access Method`. Separate multiple Labels with `;`. Names and cells must not contain literal pipes or newlines.

```markdown
## Journals

| Journal | ISSN | Group | Labels | Service | Access Method | Access URL |
| --- | --- | --- | --- | --- | --- | --- |
| Biometrics | 0006-341X | Statistics | Methods; Follow | EBSCO | carsi | |
| Annals of Applied Statistics | 1932-6157 | Statistics | Follow | Project Euclid | manual | https://projecteuclid.org/ |
```

A supplied CARSI production must match the bundled CARSI catalog exactly. An existing CARSI Service for that production is reused with its local ID and settings preserved. A new Service uses the official URL; an imported CARSI URL is never trusted. `manual` requires the supplied public HTTP(S) URL, and a same-name local Manual Service with different settings remains a conflict. A blank Service means Unresolved unless the user opts into GOKB and a unique reliable candidate is found. Choosing Unresolved explicitly in Preview keeps it unresolved. A valid supplied Service skips GOKB even when the query option is enabled. Service choices are configuration-local preferences, not proof of access or entitlement.

To share independent Services or preserve empty Group/Label entries and their order, add the following tables. Journal `Service` cells refer to these definitions by name:

```markdown
## Groups

| Group |
| --- |
| Statistics |
| Later |

## Custom Labels

| Label |
| --- |
| Methods |
| Follow |
| Unused |

## Access Services

| Service | Access URL | Access Method |
| --- | --- | --- |
| EBSCO | | carsi |
| Web of Science | | carsi |
| Project Euclid | https://projecteuclid.org/ | manual |
```

Export User Data writes this portable named format, preserving Journal, registry and Service order and assignments. The previous six-column `Journal / ISSN / eISSN / Access Service ID / Group / Labels` table is also accepted with its accompanying `Service ID / Service / Access URL / Access Method` definitions. Those foreign IDs are references within the imported file only; Allfold verifies definitions and creates or reuses local Service identities. Missing, invalid or conflicting Service definitions remain visible for correction while valid Journals can still be added without a Service.

Preview offers per-row Skip, identity candidates with source evidence, editable names/ISSNs and CARSI/Manual/Unresolved corrections. Choose **Update Preview** after edits; Confirm uses only that verified Preview. Imported identifiers that overlap multiple saved Journals are conflicts requiring correction. A single existing identity is skipped before lookup, preserving its saved fields. Preview tokens are temporary and are invalidated by changed source, choices or Settings revisions; they do not survive application restart.

The Preview form's `import_choices` JSON maps row indices to corrections. Its `candidate` value identifies the displayed OpenAlex Source and one selected identifier, for example `{"source_id":"S123","identifier":"0006-341X"}`. Preview checks that the Source contains every supplied ISSN/eISSN and that the saved name and numbers distinguish it. The supplied identifier columns are preserved. For a name-only row, the selected number is saved in the ISSN column. The Source ID is used only for the selection. Explicit CARSI/Manual corrections remain selected across subsequent **Update Preview** operations.
