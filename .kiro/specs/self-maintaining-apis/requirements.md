# Requirements Document

## Introduction

"Self-Maintaining APIs" is a "Dependabot for APIs" tool. Third-party APIs publish new OpenAPI spec versions that silently break consumer integrations. This tool takes two OpenAPI spec versions (files or URLs) and a local target repository path, computes the breaking changes between the two spec versions with severity levels, scans the repository (Python and JavaScript) for code that uses the affected endpoints and fields, proposes deterministic fixes (rename, replace, and type-adaptation rules) with no API key required, and emits a unified-diff patch plus a human-readable report. An optional LLM mode activates only when `ANTHROPIC_API_KEY` is set in the environment. When `GITHUB_TOKEN` is set, the tool opens a real pull request; otherwise it writes the PR body to a file. A single-page FastAPI web UI shows breaking changes, impacted files, the proposed diff, and an "Open PR" button. Demo fixtures in `/demo` provide a fake PaymentsAPI v1→v2 spec pair and a small sample app using v1.

## Glossary

- **Tool**: The Self-Maintaining APIs application, comprising the Spec_Differ, Impact_Scanner, Fix_Generator, Report_Writer, PR_Opener, and Web_UI components.
- **Spec_Differ**: The component that loads two OpenAPI spec versions and computes breaking changes with severities.
- **Breaking_Change**: A difference between two OpenAPI spec versions that can break consumers: removed endpoint, renamed field, removed field, changed field type, newly required parameter, or authentication scheme change.
- **Severity**: A classification of a Breaking_Change: `critical`, `major`, or `minor`.
- **Impact_Scanner**: The component that searches a target repository for usages of affected endpoints and fields in Python and JavaScript source files.
- **Impacted_File**: A repository file that references an affected endpoint or field, as identified by the Impact_Scanner.
- **Fix_Generator**: The component that produces code edits. Deterministic mode applies rename, replace, and type-adaptation rules. LLM mode additionally uses the Anthropic API and is active only when `ANTHROPIC_API_KEY` is set.
- **Patch**: A unified-diff patch describing all proposed edits.
- **Report**: The human-readable summary of breaking changes, severities, impacted files, and proposed fixes.
- **PR_Opener**: The component that opens a GitHub pull request when `GITHUB_TOKEN` is set, or writes the PR body to a file otherwise.
- **Web_UI**: The single-page web interface served by FastAPI.
- **OpenAPI_Spec**: An OpenAPI 3.x document describing an API, provided as a local file path or a URL, in JSON or YAML.
- **Target_Repo**: The local directory path of the repository being analyzed.
- **Server_Base_URL**: The API base URL declared in the top-level `servers` field of an OpenAPI_Spec; when the field is absent, the implied default base URL is `/` per the OpenAPI 3.x specification.
- **Demo_Fixtures**: The files under `/demo`: the PaymentsAPI v1 and v2 OpenAPI spec pair and the sample application using v1.

## Requirements

### Requirement 1: Load OpenAPI Spec Versions

**User Story:** As a developer, I want to provide two OpenAPI spec versions as files or URLs, so that the tool can compare them regardless of how the specs are published.

#### Acceptance Criteria

1. WHEN two valid OpenAPI spec locations (file paths or URLs, JSON or YAML, each document between 0 and 50 MB) are provided, THE Spec_Differ SHALL load both specs into memory within 10 seconds per spec, with no network request remaining pending after that period.
2. WHEN a spec location does not exist, is unreadable, or does not contain a valid OpenAPI document (invalid JSON, invalid YAML, or a document missing the required OpenAPI version field), THEN THE Spec_Differ SHALL return an error naming the invalid location and the reason within 10 seconds of the load attempt, and SHALL abort the comparison without producing any diff output.
3. IF one or both spec locations are missing or empty (null, blank string), THEN THE Spec_Differ SHALL return an error identifying which location is missing, and SHALL not attempt to load the other location.
4. WHERE a URL location is provided, THE Spec_Differ SHALL fetch the document over HTTP or HTTPS; IF the fetch fails (connection error, HTTP status of 400 or greater, or response not received within 10 seconds), THEN THE Spec_Differ SHALL return an error naming the URL and the failure reason.
5. THE Spec_Differ SHALL accept OpenAPI documents with a version string of 3.0.0 or higher in the OpenAPI version field, in both JSON and YAML formats; IF the version field is absent or below 3.0.0, THEN THE Spec_Differ SHALL return an error stating the unsupported or missing OpenAPI version and the location.

### Requirement 2: Detect Breaking Changes with Severity

**User Story:** As a developer, I want the tool to detect and classify breaking changes between two spec versions, so that I know what will break and how badly.

#### Acceptance Criteria

1. WHEN an endpoint path and HTTP method pair present in the v1 spec is absent from the v2 spec, THE Spec_Differ SHALL report a Breaking_Change of severity `critical` for that endpoint, identified by its v1 path and HTTP method.
2. WHEN a request or response body field that exists in the v1 spec is absent from the v2 spec for the same endpoint, THE Spec_Differ SHALL report a Breaking_Change of severity `major` identified by the endpoint, the field name, and its location (request or response).
3. WHEN a request or response body field name in the v2 spec differs from the v1 spec for the same endpoint while the field's type is unchanged, THE Spec_Differ SHALL report a Breaking_Change of severity `major` identifying the old field name and the new field name.
4. WHEN the declared type of a request or response field or parameter in the v2 spec differs from its declared type in the v1 spec for the same endpoint, THE Spec_Differ SHALL report a Breaking_Change of severity `major`, except when the v2 type is a strict superset of the v1 type (widening), in which case the Spec_Differ SHALL NOT report a Breaking_Change for that field.
5. WHEN a parameter that is optional in the v1 spec is marked required in the v2 spec for the same endpoint, THE Spec_Differ SHALL report a Breaking_Change of severity `major` identified by the parameter name and endpoint; WHEN a parameter that is required in the v1 spec becomes optional in the v2 spec, THE Spec_Differ SHALL NOT report a Breaking_Change.
6. WHEN the set of authentication schemes defined in the v2 spec differs from the v1 spec, including addition of a new scheme, removal of an existing scheme, or change of a scheme's type, THE Spec_Differ SHALL report a Breaking_Change of severity `critical` identifying the scheme name and the nature of the difference.
7. WHEN the Spec_Differ reports a Breaking_Change, THE Spec_Differ SHALL include in that report the endpoint path, the HTTP method, the field or parameter name where applicable, the change type from the set {endpoint-removed, field-removed, field-renamed, type-changed, parameter-became-required, auth-changed, server-base-url-changed}, and the old value and the new value where both are defined.
8. WHEN a difference between the v1 and v2 specs does not match any of the breaking-change conditions in criteria 1 through 6, THE Spec_Differ SHALL NOT report a Breaking_Change for that difference.
9. WHEN the v2 spec contains an endpoint, field, or parameter that is absent from the v1 spec and requires nothing of existing v1 clients, THE Spec_Differ SHALL NOT report a Breaking_Change.

### Requirement 3: Scan the Repository for Impacted Code

**User Story:** As a developer, I want to find the code in my repository that uses the affected endpoints and fields, so that I can see what the API change breaks.

#### Acceptance Criteria

1. WHEN Breaking_Changes have been detected, THE Impact_Scanner SHALL search the Target_Repo for usages of each affected endpoint path and field name, within 5 seconds of detection.
2. THE Impact_Scanner SHALL analyze source files with the extensions `.py`, `.js`, `.jsx`, `.ts`, and `.tsx`, and SHALL skip files of any other extension without recording an Impacted_File entry for them.
3. WHEN a source file contains a textual reference to an affected endpoint path or field name, THE Impact_Scanner SHALL record an Impacted_File entry containing: the file path, the line number of the first matching reference, the number of matching references in that file, and the matched text of each reference, with each reference recorded with a line number accurate to the exact line containing the match.
4. WHERE the Target_Repo contains between 0 and 10,000 source files, THE Impact_Scanner SHALL complete the scan within 30 seconds for a repository of 1,000 source files, with the completion time scaling no more than linearly with file count.
5. WHEN the scan completes and no source file references any affected endpoint path or field name, THE Impact_Scanner SHALL report zero Impacted_File entries and indicate that the scan completed successfully with no impacted code found.
6. IF the Target_Repo path is inaccessible, unreadable, or contains no analyzable source files, THEN THE Impact_Scanner SHALL abort the scan, indicate an error identifying the cause, and record zero Impacted_File entries.

### Requirement 4: Generate Deterministic Fixes Without an API Key

**User Story:** As a developer without an Anthropic API key, I want automatic code fixes from deterministic rules, so that the tool works end to end with no credentials.

#### Acceptance Criteria

1. WHEN a field is renamed between spec versions, THE Fix_Generator SHALL rewrite every syntactic reference to the old field name (excluding string literals and comments) to the new field name across all Impacted_Files.
2. WHEN a field is removed and a replacement field is identified in the Breaking_Change record, THE Fix_Generator SHALL replace every syntactic reference to the removed field with the replacement field name across all Impacted_Files.
3. WHEN a field's type changes between versions, THE Fix_Generator SHALL apply a type-adaptation edit at each syntactic usage site according to the following mapping: scalar-to-array wraps the value in a single-element array; array-to-scalar unwraps the first element; numeric-to-string casts the value to its string representation; string-to-numeric parses the value as the target numeric type; for any other type pair THE Fix_Generator SHALL treat the change as unfixable per criterion 6.
4. WHEN a parameter becomes required, THE Fix_Generator SHALL insert the parameter at each affected call site with a type-appropriate placeholder value: an empty string for string types, `0` for numeric types, `false` for boolean types, and `null` for object or array types.
5. THE Fix_Generator SHALL produce all deterministic fixes WITHOUT requiring `ANTHROPIC_API_KEY` or any other API credential.
6. WHEN no deterministic rule applies to a Breaking_Change, THE Fix_Generator SHALL leave the corresponding code unchanged AND SHALL add an entry to the Report containing: the Breaking_Change identifier, the affected file path and line range, and the reason no fix was applied.

### Requirement 5: Optional LLM Fix Mode

**User Story:** As a developer with an Anthropic API key, I want optional LLM-assisted fixes, so that complex changes can be fixed more thoroughly.

#### Acceptance Criteria

1. WHILE `ANTHROPIC_API_KEY` is set in the environment, THE Fix_Generator SHALL offer an LLM mode that the user must explicitly enable via configuration, and, when enabled, THE Fix_Generator SHALL apply LLM-generated fix suggestions only after they pass the same validation checks as deterministic fixes (for example: syntax-valid code, tests passing, no change to public API surface beyond the detected drift).
2. WHILE `ANTHROPIC_API_KEY` is set in the environment AND LLM mode is enabled, WHEN the LLM produces a fix suggestion, THE Fix_Generator SHALL present both the deterministic fix and the LLM-refined fix as distinct, labeled alternatives in the Report, and the deterministic fix SHALL always be included even when an LLM fix is produced.
3. WHILE `ANTHROPIC_API_KEY` is not set in the environment, THE Fix_Generator SHALL remain fully functional in deterministic mode, SHALL NOT prompt for or require a key, and SHALL complete a full fix-generation run without any network call to the Anthropic API.
4. IF the Anthropic API call fails (connection error, timeout after at most 60 seconds, rate limit, or error response), THEN THE Fix_Generator SHALL fall back to the deterministic fixes, retry the call at most 2 times before falling back, indicate in the Report which failure type occurred, and preserve all deterministic fixes unchanged.
5. IF the LLM returns a suggestion that is empty, unparsable, or fails validation, THEN THE Fix_Generator SHALL discard that suggestion, fall back to the deterministic fixes, and record the rejection reason in the Report.
6. IF the LLM API response has not arrived within 60 seconds of the request being sent (after the final allowed retry), THEN THE Fix_Generator SHALL abort the LLM mode for that run and complete the run using deterministic fixes within the same time budget as a deterministic-only run.

### Requirement 6: Emit Patch and Report

**User Story:** As a developer, I want a unified-diff patch and a human-readable report, so that I can review and apply the proposed changes.

#### Acceptance Criteria

1. WHEN fixes have been generated, THE Fix_Generator SHALL emit a single Patch in unified-diff format covering all edits to the Target_Repo, with one diff hunk per modified file.
2. IF no fixes have been generated, THEN THE Fix_Generator SHALL emit an empty Patch containing zero hunks and THE Report_Writer SHALL include a statement that no changes were proposed.
3. THE Report_Writer SHALL produce a Report in plain text or Markdown format listing each Breaking_Change with its Severity, each Impacted_File, and each proposed fix.
4. WHEN a Breaking_Change has no Impacted_File, THE Report_Writer SHALL include an entry for that Breaking_Change stating that no impacted code was found.
5. WHEN a new-requirement parameter fix inserts a placeholder, THE Report_Writer SHALL mark that placeholder with a distinct label (e.g., "MANUAL REVIEW REQUIRED") in the Report entry for that fix.

### Requirement 7: Open a Pull Request or Write the PR Body

**User Story:** As a developer, I want the fix delivered as a pull request when possible, so that I can review it in my normal workflow.

#### Acceptance Criteria

1. WHILE `GITHUB_TOKEN` is set in the environment AND a Patch and a Report exist, THE PR_Opener SHALL open a single pull request on the target repository containing the Patch as the change, with a PR body that includes the dependency name, the old and new dependency versions, and the risk or impact summary from the Report.
2. WHILE `GITHUB_TOKEN` is not set in the environment AND a Report exists, THE PR_Opener SHALL write the PR body to a local file named after the affected dependency, in the current working directory, and SHALL output the absolute path of that file.
3. IF pull request creation fails or does not complete within 120 seconds of the attempt, THEN THE PR_Opener SHALL write the PR body to a local file in the current working directory, output the absolute path of that file, and report an error indicating whether the failure was caused by authentication, repository access, or an unspecified cause, without modifying the target repository.
4. IF neither `GITHUB_TOKEN` is set in the environment nor a Report exists, THEN THE PR_Opener SHALL take no action and report that there is no pull request content to publish.

### Requirement 8: Single-Page Web UI

**User Story:** As a developer, I want a web page showing the breaking changes, impacted files, proposed diff, and an "Open PR" action, so that I can run the whole flow from the browser.

#### Acceptance Criteria

1. WHEN a user opens the Web_UI root page in a browser, THE Web_UI SHALL display, on a single page: each Breaking_Change with its severity, the complete list of Impacted_Files, and the proposed Patch rendered as a diff view.
2. WHEN the user clicks the "Open PR" button, THE Web_UI SHALL disable the button, trigger the PR_Opener, and display either a success indication containing the PR reference or an error message indicating the failure reason within 10 seconds of the PR_Opener completing.
3. WHILE an analysis is running, THE Web_UI SHALL display a progress indication and SHALL update the Breaking_Changes, Impacted_Files, and Patch display without a full page reload, with updates appearing within 5 seconds of analysis completion.
4. IF the PR_Opener fails, THEN THE Web_UI SHALL display an error message indicating the failure reason and SHALL re-enable the "Open PR" button without discarding the displayed analysis results.
5. WHERE neither `ANTHROPIC_API_KEY` nor `GITHUB_TOKEN` is set, THE Web_UI SHALL operate in deterministic mode and complete requirements 1 through 4 without external API calls.
6. IF the analysis produces zero Breaking_Changes, THEN THE Web_UI SHALL display an empty-state indication listing no Impacted_Files and an empty Patch, and SHALL disable the "Open PR" button.

### Requirement 9: Demo Fixtures

**User Story:** As a presenter, I want a fake PaymentsAPI v1→v2 spec pair and a sample app using v1, so that I can demonstrate the full flow in under 60 seconds.

#### Acceptance Criteria

1. THE Demo_Fixtures SHALL include a PaymentsAPI v1 OpenAPI_Spec and a PaymentsAPI v2 OpenAPI_Spec, each parseable as a valid OpenAPI document, and the differences between v1 and v2 SHALL exercise every Breaking_Change type listed in Requirement 2 at least once.
2. THE Demo_Fixtures SHALL include at least one sample application, written in Python or in JavaScript, that calls every v1 endpoint and references every v1 field that is removed or changed by the v2 differences, and the sample application SHALL invoke no endpoints or fields outside the PaymentsAPI v1 spec.
3. WHEN the Demo_Fixtures are used as input in deterministic mode, THE Tool SHALL complete the full flow (diff, scan, fix, patch, report) in 60 seconds or less as measured by wall-clock time from start of the diff step to completion of the report step.
4. WHERE deterministic mode is enabled, THE Tool SHALL produce identical outputs across two consecutive runs of the full flow on the unchanged Demo_Fixtures.
5. IF the PaymentsAPI v1 or v2 spec cannot be parsed as an OpenAPI document, THEN THE Tool SHALL emit an error indicating which fixture is unparseable and SHALL not proceed to the scan step.

### Requirement 10: Detect and Fix Server Base URL Changes

**User Story:** As a developer, I want the tool to detect when the API's server base URL changes between spec versions and to update my code accordingly, so that my integration points at the correct server after upgrading.

#### Acceptance Criteria

1. WHEN the Server_Base_URL of the v2 spec differs from the Server_Base_URL of the v1 spec (for example `https://api.example.com/v1` changing to `https://api.example.com/v2`), THE Spec_Differ SHALL report a Breaking_Change of severity `critical` with change type `server-base-url-changed` carrying the old Server_Base_URL as the old value and the new Server_Base_URL as the new value, with the old and new values resolved from the first entry of each spec's top-level `servers` field; WHERE a spec's top-level `servers` field is absent, THE Spec_Differ SHALL use the OpenAPI 3.x default Server_Base_URL `/` as that spec's value.
2. WHEN a Server_Base_URL-changed Breaking_Change is reported, THE Impact_Scanner SHALL search the Target_Repo's analyzable source files (Requirement 3, criterion 2) for references to the old Server_Base_URL and to the old version path segment of that URL (for example `/v1`), and SHALL record each matching file as an Impacted_File per Requirement 3, criterion 3.
3. WHEN a Server_Base_URL-changed Breaking_Change is reported, THE Fix_Generator SHALL rewrite every occurrence of the old Server_Base_URL in each Impacted_File to the new Server_Base_URL, including occurrences inside string literals, WITHOUT requiring `ANTHROPIC_API_KEY` or any other API credential.
4. WHEN an occurrence of the old version path segment cannot be uniquely attributed to the old Server_Base_URL (for example the segment also matches unrelated identifiers), THE Fix_Generator SHALL leave that occurrence unchanged and SHALL record an entry in the Report containing the file path, the line number, the matched text, and the reason the occurrence was not rewritten.
5. THE Fix_Generator SHALL include every server-base-url rewrite in the Patch as a hunk in the affected Impacted_File, and THE Report_Writer SHALL include an entry for the `server-base-url-changed` Breaking_Change listing each rewritten occurrence and each unrewritten occurrence recorded under criterion 4.
6. WHEN the Server_Base_URL is identical in both spec versions, THE Spec_Differ SHALL NOT report a `server-base-url-changed` Breaking_Change, and THE Fix_Generator SHALL make no edits related to the Server_Base_URL.
