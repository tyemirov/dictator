# Repository Policy Sections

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

## Repository Guide Requirements

These guides retain repository-specific product or operational contracts.
Preserve those contracts during shared-governance updates. Apply current agent procedures from the core policy.

- Read and retain `.mprlab/AGENTS.DOCKER.md` for its task-specific scope.

## Repository CI Requirements

Full CI, such as `make ci`, runs only inside a delivery command that the user authorizes, normally `make deploy`, or when the user names it in the current request. Use focused checks for all other work.

GitHub Actions runs the full unit suite with `make test` for every pull request and every push to `master` through `.github/workflows/unit-tests.yml`. Keep this workflow. It is routine unit validation and does not replace the `make ci` gate.

For read-only audits, use source inspection. For documentation-only changes, run the applicable document and repository checks. For changes confined to `.mprlab/`, run the Governor consistency check and `git diff --check`, and review changed prose.
