-- Retired AI04 structure, used only to exercise explicit Repository rebuild.
PRAGMA application_id=1095126084;

CREATE TABLE repository_info (singleton INTEGER PRIMARY KEY CHECK (singleton = 1), repository_id TEXT NOT NULL UNIQUE);

CREATE TABLE paper_core (
        paper_id TEXT PRIMARY KEY NOT NULL,
        metadata_generation INTEGER NOT NULL DEFAULT 1 CHECK (metadata_generation > 0),
        operation_generation INTEGER NOT NULL DEFAULT 1 CHECK (operation_generation > 0),
        body_generation INTEGER NOT NULL DEFAULT 1 CHECK (body_generation > 0));

CREATE TABLE paper_identities (
        namespace TEXT NOT NULL, normalized_value TEXT NOT NULL,
        paper_id TEXT NOT NULL REFERENCES paper_core(paper_id) ON DELETE RESTRICT,
        PRIMARY KEY (namespace, normalized_value));

CREATE INDEX identities_by_paper ON paper_identities(paper_id);

CREATE TABLE paper_metadata (
        paper_id TEXT PRIMARY KEY NOT NULL REFERENCES paper_core(paper_id) ON DELETE RESTRICT,
        payload TEXT NOT NULL CHECK (json_valid(payload)),
        abstract_generation INTEGER NOT NULL DEFAULT 1 CHECK (abstract_generation > 0));

CREATE TABLE repository_state (singleton INTEGER PRIMARY KEY CHECK (singleton = 1), revision INTEGER NOT NULL DEFAULT 0 CHECK (revision >= 0));

CREATE TABLE paper_projection (
        paper_id TEXT PRIMARY KEY NOT NULL REFERENCES paper_core(paper_id) ON DELETE RESTRICT,
        primary_namespace TEXT, primary_value TEXT,
        revision INTEGER NOT NULL DEFAULT 1 CHECK (revision > 0),
        CHECK ((primary_namespace IS NULL) = (primary_value IS NULL)));

CREATE TABLE paper_completion_selection (
        paper_id TEXT PRIMARY KEY NOT NULL REFERENCES paper_core(paper_id) ON DELETE RESTRICT);

CREATE TABLE paper_completion (
        paper_id TEXT PRIMARY KEY NOT NULL REFERENCES paper_core(paper_id) ON DELETE RESTRICT,
        task_id TEXT NOT NULL UNIQUE, operation TEXT NOT NULL CHECK (operation IN ('api', 'web')),
        status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'partial', 'failed', 'cancelled', 'interrupted')),
        automatic INTEGER NOT NULL CHECK (automatic IN (0, 1)),
        cancel_requested INTEGER NOT NULL CHECK (cancel_requested IN (0, 1)),
        reason TEXT CHECK (reason IS NULL OR length(reason) <= 240));

CREATE TABLE provider_empty_lookup (
        provider TEXT NOT NULL, namespace TEXT NOT NULL, identifier TEXT NOT NULL, capability TEXT NOT NULL,
        PRIMARY KEY (provider, namespace, identifier, capability));

CREATE TABLE research_workspace (
        workspace_id TEXT PRIMARY KEY NOT NULL,
        name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
        deleted_at TEXT,
        context TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(context)),
        context_revision INTEGER NOT NULL DEFAULT 0 CHECK (context_revision >= 0));

CREATE TABLE workspace_membership (
        workspace_id TEXT NOT NULL REFERENCES research_workspace(workspace_id) ON DELETE RESTRICT,
        paper_id TEXT NOT NULL REFERENCES paper_core(paper_id) ON DELETE RESTRICT,
        PRIMARY KEY (workspace_id, paper_id));

CREATE INDEX memberships_by_paper ON workspace_membership(paper_id);

CREATE TABLE workspace_exclusion (
        workspace_id TEXT NOT NULL REFERENCES research_workspace(workspace_id) ON DELETE RESTRICT,
        exclusion_id TEXT NOT NULL, title TEXT,
        PRIMARY KEY (workspace_id, exclusion_id));

CREATE TABLE workspace_exclusion_identity (
        workspace_id TEXT NOT NULL, namespace TEXT NOT NULL, normalized_value TEXT NOT NULL,
        exclusion_id TEXT NOT NULL,
        PRIMARY KEY (workspace_id, namespace, normalized_value),
        FOREIGN KEY (workspace_id, exclusion_id)
            REFERENCES workspace_exclusion(workspace_id, exclusion_id) ON DELETE CASCADE);

CREATE INDEX exclusion_identities_by_record ON workspace_exclusion_identity(workspace_id, exclusion_id);

CREATE TABLE workspace_staging (
        staging_id TEXT PRIMARY KEY NOT NULL,
        workspace_id TEXT NOT NULL REFERENCES research_workspace(workspace_id) ON DELETE RESTRICT,
        identities TEXT NOT NULL CHECK (json_valid(identities)),
        metadata TEXT NOT NULL CHECK (json_valid(metadata)),
        suggested_paper_id TEXT REFERENCES paper_core(paper_id) ON DELETE SET NULL,
        quarantined INTEGER NOT NULL DEFAULT 0 CHECK (quarantined IN (0, 1)));

CREATE TABLE workspace_search_history (
        search_id TEXT PRIMARY KEY NOT NULL,
        workspace_id TEXT NOT NULL REFERENCES research_workspace(workspace_id) ON DELETE RESTRICT,
        query TEXT NOT NULL CHECK (json_valid(query)),
        execution TEXT NOT NULL CHECK (json_valid(execution)),
        started_at TEXT, ended_at TEXT, reason TEXT, issue TEXT,
        retrieved_count INTEGER NOT NULL DEFAULT 0 CHECK (retrieved_count >= 0),
        matched_count INTEGER CHECK (matched_count >= 0),
        identified_count INTEGER NOT NULL DEFAULT 0 CHECK (identified_count >= 0),
        new_count INTEGER NOT NULL DEFAULT 0 CHECK (new_count >= 0));

CREATE TABLE search_history_result (
        search_id TEXT NOT NULL REFERENCES workspace_search_history(search_id) ON DELETE CASCADE,
        position INTEGER NOT NULL CHECK (position >= 0),
        identities TEXT NOT NULL CHECK (json_valid(identities)),
        title TEXT, staging_id TEXT, paper_id TEXT REFERENCES paper_core(paper_id) ON DELETE SET NULL,
        exclusion_id TEXT, created_new INTEGER NOT NULL DEFAULT 0 CHECK (created_new IN (0, 1)),
        admitted INTEGER NOT NULL DEFAULT 0 CHECK (admitted IN (0, 1)),
        identified INTEGER NOT NULL DEFAULT 0 CHECK (identified IN (0, 1)),
        PRIMARY KEY (search_id, position));

CREATE INDEX membership_order_by_workspace ON workspace_membership(workspace_id);

CREATE INDEX exclusions_by_workspace ON workspace_exclusion(workspace_id);

CREATE UNIQUE INDEX staging_by_workspace ON workspace_staging(workspace_id, staging_id);

CREATE INDEX active_staging_by_workspace ON workspace_staging(workspace_id) WHERE quarantined = 0;

CREATE TABLE workspace_staging_identity (
        workspace_id TEXT NOT NULL, namespace TEXT NOT NULL, normalized_value TEXT NOT NULL,
        staging_id TEXT NOT NULL,
        PRIMARY KEY (workspace_id, namespace, normalized_value),
        FOREIGN KEY (workspace_id, staging_id)
            REFERENCES workspace_staging(workspace_id, staging_id) ON DELETE CASCADE);

CREATE INDEX staging_aliases_by_record ON workspace_staging_identity(workspace_id, staging_id);

CREATE INDEX staging_aliases_across_workspaces ON workspace_staging_identity(namespace, normalized_value);

CREATE INDEX searches_by_workspace ON workspace_search_history(workspace_id);

CREATE INDEX open_searches ON workspace_search_history(workspace_id) WHERE started_at IS NOT NULL AND ended_at IS NULL;

CREATE INDEX searches_by_staging ON search_history_result(staging_id);

CREATE INDEX results_by_search_staging ON search_history_result(search_id, staging_id);

CREATE INDEX results_by_search_paper ON search_history_result(search_id, paper_id);

CREATE INDEX results_by_search_exclusion ON search_history_result(search_id, exclusion_id);

CREATE TABLE search_history_result_identity (
        search_id TEXT NOT NULL, namespace TEXT NOT NULL, normalized_value TEXT NOT NULL,
        position INTEGER NOT NULL,
        PRIMARY KEY (search_id, namespace, normalized_value, position),
        FOREIGN KEY (search_id, position) REFERENCES search_history_result(search_id, position) ON DELETE CASCADE);

CREATE INDEX search_result_aliases ON search_history_result_identity(search_id, position);

CREATE TABLE paper_material (
        material_id TEXT PRIMARY KEY NOT NULL,
        paper_id TEXT NOT NULL REFERENCES paper_core(paper_id) ON DELETE RESTRICT,
        kind TEXT NOT NULL CHECK (kind IN ('body', 'supplement')),
        relative_path TEXT NOT NULL UNIQUE, source_url TEXT, source_version TEXT,
        size_bytes INTEGER CHECK (size_bytes IS NULL OR size_bytes >= 0),
        acquired_at TEXT NOT NULL,
        available INTEGER NOT NULL CHECK (available IN (0, 1)),
        display_name TEXT CHECK (display_name IS NULL OR length(display_name) BETWEEN 1 AND 240),
        acquisition TEXT NOT NULL DEFAULT 'download' CHECK (acquisition IN ('download', 'import')),
        file_device TEXT NOT NULL, file_inode TEXT NOT NULL,
        pdf_source TEXT CHECK (pdf_source IN ('P1', 'P2', 'P3', 'P4', 'P5')),
        fallback_used INTEGER CHECK (fallback_used IN (0, 1)),
        CHECK ((pdf_source IS NULL) = (fallback_used IS NULL)));

CREATE UNIQUE INDEX current_body_by_paper ON paper_material(paper_id) WHERE kind = 'body';

CREATE INDEX materials_by_paper ON paper_material(paper_id, acquired_at, material_id);

CREATE TABLE paper_download (
        paper_id TEXT NOT NULL REFERENCES paper_core(paper_id) ON DELETE RESTRICT,
        target_key TEXT NOT NULL,
        metadata_generation INTEGER NOT NULL CHECK (metadata_generation > 0),
        operation_generation INTEGER NOT NULL CHECK (operation_generation > 0),
        body_generation INTEGER NOT NULL CHECK (body_generation > 0),
        attempt INTEGER NOT NULL CHECK (attempt > 0), lifecycle_id TEXT NOT NULL,
        primary_namespace TEXT NOT NULL, primary_value TEXT NOT NULL,
        material_id TEXT NOT NULL UNIQUE, task_id TEXT NOT NULL UNIQUE, expected_material_id TEXT,
        operation TEXT NOT NULL CHECK (operation IN ('download', 'import')),
        mode TEXT NOT NULL CHECK (mode IN ('initial', 'repair', 'replace')),
        display_name TEXT CHECK (display_name IS NULL OR length(display_name) BETWEEN 1 AND 240),
        status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'failed', 'cancelled')),
        reason TEXT CHECK (reason IS NULL OR length(reason) <= 240),
        output TEXT CHECK (output IS NULL OR json_valid(output)),
        PRIMARY KEY (paper_id, target_key));
