# Deployment And Native Preparation Policy

Read this guide for deployment manifests, release, publication, deployment, or native preparation.
Apply each section only when its stated condition applies. Preserve the selected product and platform contracts.

## Selected Manifest Contract

The operator approved the v8 source cutover for this application.
This cutover preserves existing provider data and the permanent state-v1 contract.

- Keep the selected application manifest versionless.
- Keep `owner`, `release`, and `lifecycle` as the required baseline fields.
- Use the three catalogs `resources`, `artifacts`, and `targets`.
- Declare the existing GHCR repository in `resources.ghcr.repositories[]`. Bind the service image through `image.artifact` and `image.registry`.
- Reject authored `publications` and `publication` references.
- Use explicit identity lists and ordered command lists.
- Declare CI and execution policy in the selected manifest's `lifecycle` field.
- Reject obsolete root collection shapes, unknown fields, and `schema_version`.

## Static Website Hosting

Apply this section to deployment or publication work for a browser frontend.

- Use GitHub Pages as the production host for each deployable browser frontend.
- Declare the browser frontend with a `targets.github_pages.sites[]` declaration in `.mprlab/deploy/resources.yml`.
- Use `gh-pages` as the publication branch.
- The GitHub Pages repository can differ from the application repository.
- Keep API and service routes on hostnames that differ from the website hostname.
- Reserve the GitHub Pages domain and its `www` hostname for GitHub Pages.
- Treat a container as an artifact source only when its static output goes to GitHub Pages.
- Verify publication through the public website and `/.mprlab-release.json`.
- Run the Governor check after each selected manifest change and before each release, publish, or deploy operation.

## Gateway Lifecycle Execution

Apply this section when the repository uses the selected-manifest lifecycle or owns Gateway infrastructure operations.

- Use the installed `fwd` runtime for application and infrastructure operations.
- Use `make deploy` as the full application operator command.
- Delegate it to `fwd deploy --app-root` for full CI, preparation, publication, and deployment.
- `make deploy` does not replace the pull-request unit-test workflow in `.mprlab/POLICY.md`. Keep that workflow in GitHub Actions.
- When optional `release` or `publish` targets exist, delegate each target to the FWD command with the same name.
- Check the selected version and platform with `fwd version --json`. Review the resolved plan with `fwd app-plan-release` from the application root. Governor checks structure. FWD validates the complete manifest and all three phase policies before effects.
- Use a clean checkout synchronized with the remote default branch. Refresh remote version tags and reuse the tag for that source on retry. A subsequent commit requires the next version.
- Use `release` to prepare outputs and `publish` to verify external deliveries. Disclose and preflight any submission that the build itself performs.
- Use `deploy` to complete missing work and verify every selected result. With no deployment actions, an ordinary invocation finishes at verified publication and preserves runtime graphs without production inventory or state access.
- Check the exact remote `mprlab-publication.json` before CI or assembly. Reuse verified work and observe uncertain provider effects before retrying. Reconcile drift and pending work even when versions match.
- Use `fwd app-deploy-set` only for explicitly selected, published roots with gateway state. Run controller-owned graphs and applications that declare `resources.google_cloud` or `resources.aws` individually. A publication-only member cannot retire active runtime resources or pending cleanup.
- Select local start and stop requirements through [Application Onboarding](AGENTS.PRODUCT.md#application-onboarding).
- Keep `app-release`, `app-publish`, and `app-deploy` as internal manifest policy identifiers.
- Pass the selected application Git root through `--app-root`.
- Use `FWD_EXECUTABLE` for an explicit installed command.
- Preserve application source validation, release policy, resource ownership, private inputs, and sealed receipts.
- Keep each operation and its child calls on one captured runtime package and dependency environment.
- Keep Gateway inventory and private config under `FWD_OPERATOR_ROOT`.
- Use `$HOME/.config/fwd` as the default operator root.
- Select an explicit version with `fwd install --version <version> --repo-root <path>` to change the active runtime.
- For FWD itself, use its source checkout for the `source-release`, `source-publish` and `source-deploy` commands. Its repository CI runs only inside those commands.
- Keep installation, application operations, and operator-controlled production activation as separate gates.

## Manifest Environment Resolution

Use this contract for Gateway lifecycle operations that use a selected manifest.

- Require a literal relative or absolute `environment.source` path when the manifest contains a variable reference.
  This includes public `${NAME}` references, private `variable` entries, and variable references in private `value` expressions.
- A literal-only manifest can omit `environment.source`.
- Use the selected consuming repository as the root for relative paths.
- Do not use a default path or examine other paths for environment files.
- Reject a missing, unreadable, or invalid selected file even for a literal-only manifest.
- Read the selected file once during manifest processing.
- Resolve all variable references in the manifest from the selected file alone.
  Process values cannot supply missing assignments or override file values.
- Reject the manifest if a referenced variable has no assignment.
  Report all missing variable names and their manifest locations together. Include the selected file path when present.
- Validate the configuration before CI, builds, host contact, or provider effects.
- Keep private values out of error messages and public diagnostics.
- Give the validated configuration to subsequent operations.
- Use only the validated configuration in downstream Go, Python, Ansible, and shell operations.
  Do not reread the file or resolve manifest references again.
- Supply deployment, publication, and signing credentials from the validated configuration.
- Keep private configuration values outside public artifacts, plans, receipts, state documents, and logs.
- Keep each selected application's validated configuration separate.
- Validate all selected manifests before application-set effects.
- Use only the selected resources and their specified dependency tree for readiness checks.

The selected manifest owns the deployment specification. Its environment file supplies referenced values.
Tool settings such as `PATH` and `FWD_OPERATOR_ROOT` remain separate from manifest variable resolution.
Provider-native credential stores are provider inputs under their specified contracts.
They cannot supply Gateway configuration that the selected manifest does not include.

## Native Preparation Authority

The operator selected this contract on October 26, 2026.

- Let CocoaPods and Gradle own dependency resolution and native metadata.
- Use ordinary `pod install` for native dependency preparation.
- Keep preparation records limited to application identity, configuration, dependency versions, toolchain versions, and completed command results.
- Do not use file hashes, fingerprints, whole-file comparisons, or lock restoration as readiness gates.
- Verify required native files and their selected application configuration.
- Permit native metadata changes that retain the required configuration.
- Keep asset and plugin freshness outside configuration verification claims.
- Preserve native command failures, signing checks, application versions, build numbers, and provider results.

## Gateway Credential Inputs

Apply this section when Gateway credentials are necessary.

- Find credential references in the selected manifest and resolve them during manifest processing.
- Check missing assignments only in the file selected by `environment.source`.
- Keep certificate and key artifact paths specified in the validated configuration.
- Apply the general Credential Discovery gate in `POLICY.md` before reporting a credential blocker.

## Single Manifest Authority

- Use `.mprlab/deploy/resources.yml` as the only tracked production deployment file for a deployable application.
- Keep local orchestration outside `.mprlab/deploy/` and outside production lifecycle inputs.
- Use only the environment source explicitly selected by the manifest for private file inputs.
- Preserve application source validation and the Gateway-owned lifecycle boundary.
