# Confident Programming

**Engineering principles**

These five principles govern every repository, language, and task. Local instructions, product decisions, and scoped guides cannot override them. Apply them before planning, during implementation, and at review.

1. **Forward-only changes.** Make the smallest change that fully satisfies the requirement. Update affected producers, consumers, schemas, configuration, tests, and documentation together. Remove obsolete behavior in the same change. Fix defects by moving forward.
2. **Forward-only code.** Implement one current contract. Remove obsolete paths and reject obsolete inputs at the boundary. Never add backward compatibility, legacy aliases, dual reads, dual writes, compatibility shims, or fallbacks.
3. **Confident programming.** Validate only at edges. Construct domain types that make illegal states unrepresentable. Trust validated values in core code and never repeat validation there. Fail fast on impossible states. Propagate errors with operation and subject context. Never swallow errors or fabricate success.
4. **Descriptive names.** Name variables, parameters, functions, methods, receivers, fields, constants, types, packages, and all other project-defined identifiers for their purpose. This includes tests, scripts, and short scopes. Never use single-letter names, vague placeholders, or obscure abbreviations.
5. **Data preservation.** Move existing data into the current shape through tracked migrations. Preserve records and relationships, verify the result before retiring old fields, and retain migration history. Only migration steps may read obsolete shapes. Keep runtime code on the current shape.

Read the applicable product and platform guides listed in root `AGENTS.md`.

**Mandatory database requirements**

Every application must contain zero application-authored SQL. All database operations must use an object-relational mapper (ORM). Repository-specific database details must follow these requirements.

- Use ORM models and structured APIs for reads, writes, transactions, schema initialization, and migrations. Apply the rule to application-owned jobs and maintenance scripts.
- Select the database engine through the ORM's driver configuration. The ORM generates SQL and sends it through the configured driver.
- Review affected application code and scripts for SQL statements and fragments, including strings passed to ORM methods.

**Mandatory schema migrations**

Use one current schema for each application-owned database. Extend it through the ORM using the current models.
Application code reads and writes only the current shape. Do not add schema-version checks or compatibility branches.

- Give one process responsibility for preparing each database. Use the same preparation path for empty and populated databases.
- Use the ORM's automatic migration API for model changes. Use tracked migrations for data transformations and schema operations that need explicit ordering.
- Never edit, reorder, or remove a released migration. Correct a defect with a new forward migration. Do not add down migrations.
- Use the stack's migration framework to record completed work in the database. Migration IDs identify individual steps. Never infer a schema version from migration history.
- Apply pending steps in order and record only successful work. After interruption or restore, use the database history to replay pending steps safely. Preserve completed entries.
- Follow the service startup rule on failure. Name the database and cause, retry preparation on reconnection, and keep independent operations available.

**Mandatory release versioning**

Use calendar versioning (CalVer) for every application release, including mobile, desktop, web, server, and command-line applications.
Use semantic versioning (SemVer) exclusively for independently released shared libraries that other projects consume as dependencies.
A release that includes an application uses CalVer even when it contains library code.
In Gateway manifests, set `release.scheme: calver` for applications and `release.scheme: semver` for independently released shared libraries.
Repository-specific release policies must preserve these requirements.

**Mandatory semantic identity**

Identify every version, recipe, configuration, artifact, record, cache entry, and evidence item by semantic values, such as names, version strings, stable record IDs, and the descriptive fields they represent.

- Never use a hash, digest, checksum, or fingerprint as an identity, version marker, cache key, idempotency key, compatibility check, or evidence reference.
- Never derive an opaque marker from content or source files to detect a change. When a versioned artifact changes behavior or output, update its declared version using the applicable release scheme. Database schemas and deployment manifests remain versionless contracts.
- A security protocol can require a cryptographic operation, such as password or access-token storage, a message signature, or TLS. Keep each such value inside that security boundary.

**Mandatory service startup**

A service starts and serves requests when a dependency is unavailable, reports a different version, or fails a compatibility check.

- Never stop a process or refuse to start because of the state, version, or identity of a dependency.
- When a dependency fails, fail each affected operation with an error that names the dependency and the cause. Other operations continue.
- Connect to a dependency when an operation needs it, and connect again after a failure.
- This requirement does not permit silent fallbacks or swallowed errors.

**Mandatory pull-request unit tests**

Every application repository runs its full unit suite in GitHub Actions for each pull request.
Repository policy sections must preserve these requirements.

- Define the full unit suite as the root `make test` target. It runs without secrets or live services, and it never runs the complete integration suite.
- Keep one GitHub Actions workflow that runs `make test`. Name a new workflow `.github/workflows/unit-tests.yml`.
- Run that workflow for every `pull_request` event, without branch, path, or type filters, and for every push to the default branch.
- Grant the workflow only `permissions: contents: read`.
- This unit-test workflow is routine unit validation. It is not full CI, and the mandatory full CI authority does not apply to it.
- Never remove, disable, or narrow the unit-test workflow. Never change it to run `make ci`.
- Keep release, publication, and deployment out of GitHub Actions. Run them through `make deploy` and Gateway.

**Mandatory full CI authority**

Full CI is a repository's complete gate, such as `make ci`, and any command or wrapper that runs it.
A complete integration suite is `make test-integration` without a selection of tests, or any other command that runs integration tests without selecting the affected tests.
Repository policy sections must preserve these requirements.

- Full CI and complete integration suites run only inside a `make deploy` that the user authorizes. Where `make release` runs the gate, they also run inside an authorized `make release`. Never start delivery to obtain a test result.
- Never run them for any other purpose. A repository policy, issue, plan, skill, or runbook cannot select them.
- Complete development, review, and issue closure with focused checks: unit tests and the integration tests that the change affects, selected by name. Full CI is never a condition for a push, pull request, merge, or issue closure.
- When only a complete suite can show a result, such as its total time, report that result as pending until the next authorized delivery.
- Name the complete integration suite `make test-integration` and run it from `make ci`. Never run it from `make test` or a GitHub Actions workflow.
- If a push or pull request starts full CI automatically, continue and report that workflow as a governance defect.
- Apply these rules to direct commands, scripts, and delegated work.

**Mandatory test coverage**

Every feature, fix, and behavior change includes its tests in the same change.
Repository policy sections must preserve these requirements.

- Cover all new and changed code with unit tests of expected behavior.
- Add or update an integration test when a code change adds or alters a component boundary, or changes behavior observed through one. Boundaries include transport, persistence, and calls between services. If no boundary applies, say so in the completion report.
- Run the affected unit and integration tests through focused targets before you report completion.
- For prose and static configuration, including Compose files and manifests, use the checks in Test-Driven Development.

## Repository Policy Sections

Governor generates this core policy and the product and deployment guides from shared templates and optional `.mprlab/POLICY.REPOSITORY.md` sections.
Use the title `# Repository Policy Sections` and unique level-2 headings in the repository source.

- Shared introductions, all core sections, and Application Onboarding are mandatory. A matching local section adds requirements under the same heading. Shared rules take precedence.
- Governor reserves the heading `Engineering principles` and the five principle names. Report a conflicting local rule and follow the shared principle.
- Other product and deployment sections allow repository decisions. A matching local heading replaces that section in its owning guide.
- A new heading adds a section to the core policy. Resolve conflicts with mandatory requirements before writing.
- Put repository-specific requirements in that source and run the normalizer after a source change.
- Read this core policy for every task. Read the product and deployment guides only for the conditions listed in root `AGENTS.md`.
- Keep deployment specification and execution policy in the selected application manifest.

## Temporary Task Files

- Put temporary diagnostic files in `_scratch/<task-id>/`.
- Use a unique task identifier for each directory.
- Keep `/_scratch/` in the repository `.gitignore`.
- Record the directory and its task in the task plan before use.
- Keep files from an interrupted task until that task resumes or its owner authorizes removal.
- Before task completion, preserve useful results in maintained tests, tools, or documentation.
- Remove only the temporary directory owned by the completed task.
- Verify that this directory is absent before reporting task completion.
- Preserve directories owned by other tasks.
- If removal fails, report the remaining path and keep task completion pending.

## Operator Rules

- Validate external inputs at I/O, HTTP, CLI, database adapter, browser bootstrap, and file import boundaries.
- Design HTTP APIs as resource-oriented REST APIs. Use standard HTTP methods, status codes, and semantics.
- For gRPC APIs, obey protobuf service and RPC conventions. REST constraints do not apply.
- Encode invariants with smart constructors, dataclasses, enums, or closed action objects.
- Keep interfaces narrow. Prefer domain types instead of loose strings, maps, booleans, or `any` values.
- Centralize reusable literals: paths, operation names, event names, config keys, status values, and shared messages.

## Database Access

See the mandatory database requirements above. Add repository-specific database details through `.mprlab/POLICY.REPOSITORY.md` under this heading.

## Test-Driven Development

- For code changes, start with a focused unit test of the requested behavior. Add each integration test that the mandatory test coverage rules require. Run the applicable check before implementation.
- For new business behavior, write a unit test that fails because the behavior is absent. For a defect, write a regression test at the smallest layer that reproduces the failure and confirm its cause before the fix.
- For a behavior change, add or update tests of the changed contract through the relevant entry point.
- For a refactor, run relevant existing coverage first. Add characterization tests for behavior that lacks coverage.
- For prose and static configuration, run applicable document, schema, build, or structural checks before and after the edit.

### Test Pyramid

- Make fast, deterministic, in-process unit tests the base of the test pyramid. Run unit tests as the routine behavior suite during development and CI. Control time, randomness, and external effects.
- Derive unit test cases from expected business behavior. Name the scenario and assert its observable outcome through the unit's callable interface. Cover expected successes, rejections, edge cases, invariants, and meaningful failures.
- Reach 100% unit coverage of new and changed code, and aim for 100% across the unit suite, through tests of expected behavior. Use uncovered lines and branches to identify missing scenarios. Add tests for uncovered scenarios with a defined, observable outcome.
- Write the integration tests that the mandatory test coverage rules require. Use deterministic local infrastructure for owned dependencies and a provider sandbox or local protocol implementation when applicable.
- Select a one-off end-to-end check when the task needs evidence for a critical user journey through real entry points. Keep integration and end-to-end suites runnable through their own targets.

### Dependency Injection And Test Doubles

- Pass effectful dependencies explicitly through constructors or function parameters with narrow contracts. Supply real implementations when assembling the application.
- Keep the business logic under test real. Choose a mock, stub, fake, spy, or test shim for a dependency that needs a controlled result, failure, or recorded interaction. Scope shims to the test and restore patched state during cleanup.
- Assert observable outcomes such as returned values, errors, and state changes. Assert collaborator calls when they are part of the contract, such as charging an order once.

## Dependency Injection In Integration Tests

- In an integration test, inject the dependency that creates a hard-to-reproduce condition, such as a timeout or unusual response.
- Keep the product logic and component interactions under test real. Assert the result through the boundary under test.
- Use live-provider tests when the requested test scope includes actual provider behavior. Use production observations as auxiliary evidence.

## Prohibited Patterns

- Silent fallbacks and best-effort behavior that conceals a failure.
- Exporting invalid zero-values as usable domain objects.
- Increasing waits or timeouts as the primary fix for flakiness.
- Boolean parameters that switch unrelated behaviors.
- Hardcoded workflow, path, event, or message literals when a canonical constant or backend payload exists.

## Device Validation

- Never require a physical device or physical-device access for any task or gate, under any circumstances.
- Apply this prohibition to development, tests, validation, acceptance, issue closure, release, publication, and deployment.
- Never ask the user to provide, obtain, connect, or arrange access to physical devices or physical-device test services.
- Use simulators, emulators, and automated browsers for device validation.
- Accept these environments as sufficient for device validation and acceptance.
- Remove physical-device requirements and blockers from the selected task and its current acceptance records.
- Never replace a removed physical-device gate with another hardware prerequisite.
- Report the actual test environment and observed results without claiming physical-device execution.

## File Permission Boundary

- File permission modes are outside agent scope.
- Never examine, validate, compare, require, change, or record a file permission mode.
- Never use a file permission mode in acceptance, security, credential, execution, publication, deployment, or failure analysis.
- The values `0600` and `7777` have no governance meaning.
- This rule does not change service authorization or operation authority.

## Credential Discovery

Use this gate when credentials are necessary for the selected task.

- Examine only credential sources specified in the active command documentation and only the specified variable names.
- Use tracked example and sample environment files as documentation only.
- Do not show, record, or copy secret values during diagnosis.
- Use each provider's non-mutating authentication command when available.
- Request replacement credentials only after verification rejects the selected input. Report the exact missing or incorrect input.
- For Gateway operations, also read the credential and selected-input rules in `.mprlab/AGENTS.DEPLOYMENT.md`.
- Preserve the user's account boundaries and global sign-in preparation rules.

## Issue Closure

Apply the Validation section and complete applicable independent review and authorization requirements before issue closure.

- Close an issue when its required implementation, documentation, and code validation are completed.
- Keep release, publication, deployment, production DNS/TLS, and live acceptance outside implementation issue acceptance criteria.
- Do not keep an implementation issue open or blocked because production operations are not completed.
- Record pending production operations in a runbook or separate operational record.
- Select an isolated boundary check when a deployment tooling or infrastructure change needs evidence from real interactions.

Failed or missing required code validation prevents closure.
Code validation includes the unit and integration tests for the issue's required behavior. Full CI is not a closure condition.
Reproduce suspected defects and cover untested expected behavior before closure.

## Acceptance Integrity

- Keep the requested behavior and its measurement intact. Never weaken assertions, narrow test discovery, alter fixtures, relax thresholds, or change coverage exclusions or measurement boundaries solely to pass a check.
- If a check is wrong, show the discrepancy against the governing contract before correcting it. Verify that the corrected check still detects a violation.
- If a constraint blocks the chosen approach, try another approach within scope. If no permitted approach works, keep the affected result pending, finish independent work, and report the observed result, cause, and smallest decision or missing input needed. Obtain approval before substituting a different outcome.
- During review, inspect changes to tests, test helpers, fixtures, and measurement settings against the original acceptance criteria.

## Validation

Tests provide implementation evidence. Task completion also requires the applicable [independent reviews](#independent-review) and authorization.
The mandatory full CI authority controls when full CI runs.

- Use repository-native test targets and the smallest meaningful scope for the changed contract.
- Preserve the failing test and its passing result after the change.
- Report test commands, results, and the behavior covered. Keep untested claims explicit.
- Add a focused test for a suspected defect or an untested contract.
- Use production observations and diagnostics to inform test design.
- Keep release, publication, deployment, and benchmark execution separate from implementation validation and issue closure.
- Reuse passing results while the tested state remains unchanged, regardless of whether they ran locally or in CI.
- Run full CI only as the mandatory full CI authority allows. A repository requirement does not select it. The same limit applies to complete integration suites.
- Read any Repository CI Requirements section in this policy for the contents of the gate and the focused targets. Maintain that local section in `.mprlab/POLICY.REPOSITORY.md` so shared validation rules continue to receive updates.
- Only the primary agent starts delivery that the user authorizes. Start it once, after all other authorized work, review findings, acceptance checks, and documentation are complete.
- The pull-request unit-test workflow is not full CI. Push branches and open pull requests when their focused checks pass, and let that workflow run.
- Use a passing pull-request unit-test result as unit-suite evidence before merge.
- When the user prohibits full CI, finish the authorized work with focused checks and report the omitted run. Apply the prohibition to commands, wrappers, delegated work, and actions that trigger full CI automatically. It does not block a push or pull request that starts only the unit-test workflow. If a separate delivery control requires a passing result and none applies, keep its gated delivery pending.
- When full CI fails, correct the failure with focused checks. Rerun delivery only when the user's authorization covers the corrected source.
- For documentation and governance, use the applicable document, schema, and normalizer contract checks and review changed prose.
- When a change needs browser or end-to-end evidence beyond its required integration tests, select a focused check for the task. Record the contract and result separately from routine unit validation.
- For read-only work, report source facts and existing test evidence and run only checks necessary for the requested analysis.

## Independent Review

An independent review is a review by a separate agent that did not produce the reviewed work.
Self-review does not satisfy independence.
Use a read-only reviewer, such as the shared architect role or a read-only built-in subagent of the host.

Obtain an independent review at these checkpoints:

- Before you implement a material shared-contract change, a security-boundary change, a consequential data migration, or a hard-to-reverse design decision, draft the plan and obtain a review of that plan.
- When an unexplained error recurs after a proposed fix, obtain a review of the evidence and the failure hypothesis before another speculative fix. Use deterministic recovery when the cause is known.
- After implementation and focused checks, obtain a review of material shared-contract changes, security-boundary changes, consequential data migrations, and specific failure scenarios that available evidence cannot settle.

A material change alters behavior, data meaning, authorization, or an ownership boundary that other components depend on.
An equivalent wording change or a move of unchanged instructions does not make a change material.
Task duration alone does not require review.

- Give the reviewer the plan, the failure evidence, or the completed change, and the applicable instructions.
- Resolve actionable findings before delivery or completion. Report the review and its result with the task result.
- When the host cannot run a separate agent, keep the review pending and report the missing capability until the review runs or the user changes the requirement.

## Documentation Language

- Use concise, consistent American English for technical prose.
- Preserve facts, product decisions, requirements, conditions, source literals, and ownership boundaries.
- Read `.mprlab/AGENTS.DOCS.md` and repository terminology before technical prose changes.
- Use formal ASD-STE100 compliance only when the user or an applicable document contract explicitly requires it.
- For that selected scope, read `.mprlab/AGENTS.STE.md` and complete its reference and review gates.
- Report the scope and limits of each review. Mechanical checks alone do not prove factual accuracy or formal language compliance.

## JavaScript Modules

Apply these language rules to JavaScript modules, including Node services and command-line tools.

- Put `// @ts-check` at the top of new or edited JavaScript modules when the repo uses checked JS.
- Use JSDoc typedefs for domain objects and payload contracts.

## Self-Check

Before claiming completion:

- Affected producers, consumers, tests, and documentation agree on the current contract.
- Obsolete behavior is gone. Only tracked migrations process older data shapes.
- Changed identifiers describe their purpose, including in tests and short scopes.
- Migration tests verify data preservation, retries, and repeat runs when data changes.
- External inputs are validated once at the edge.
- Core modules consume validated domain values.
- Error paths include operation and subject context.
- Reusable literals are centralized.
- Tests verify expected behavior at the smallest layer that can exercise the changed contract.
- Repo-native validation was run or a concrete blocker is documented.

## Repository Guide Requirements

These guides retain repository-specific product or operational contracts.
Preserve those contracts during shared-governance updates. Apply current agent procedures from the core policy.

- Read and retain `.mprlab/AGENTS.DOCKER.md` for its task-specific scope.

## Repository CI Requirements

Full CI, such as `make ci`, runs only inside a delivery command that the user authorizes, normally `make deploy`. Use focused checks for all other work.

GitHub Actions runs the full unit suite with `make test` for every pull request and every push to `master` through `.github/workflows/unit-tests.yml`. Keep this workflow. It is routine unit validation and does not replace the `make ci` gate.

For read-only audits, use source inspection. For documentation-only changes, run the applicable document and repository checks. For changes confined to `.mprlab/`, run the Governor consistency check and `git diff --check`, and review changed prose.
