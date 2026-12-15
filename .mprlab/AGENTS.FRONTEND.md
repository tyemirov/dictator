# AGENTS.FRONTEND.md

## Scope

This file gives rules for browser frontends. Obey root `AGENTS.md` and `.mprlab/POLICY.md` for shared workflow and validation rules.

## Principles

- Build semantic markup that mirrors the domain.
- Components render validated state and emit user intent.
- Keep transport, persistence, and backend payload validation in explicit adapter modules.
- Keep route strings, endpoint paths, storage keys, event names, and workflow codes in constants or backend payloads.
- Do not use anonymous wrapper-heavy markup when semantic elements or custom elements are applicable.

## JavaScript

- Use ES modules.
- Put `// @ts-check` at the top of new or edited checked JavaScript modules.
- Use JSDoc typedefs for domain objects, component props, and backend payloads.
- Do not mutate imported bindings or function parameters.
- No implicit globals.
- No stray `console.log`.

## UI State

Obey the binding [automatic data updates and persistence](AGENTS.PRODUCT.md#automatic-data-updates-and-persistence) principle.

- Keep one source of truth for workflow state.
- Derive display values instead of duplicating derived state.
- Dispatch intent-specific events.
- Clean up timers, subscriptions, object URLs, observers, and pending async work.
- Do not catch and ignore invariant violations.

## Production Hosting

- Apply [Static Website Hosting](AGENTS.DEPLOYMENT.md#static-website-hosting) to deployable browser frontends.
- For GitHub Pages, verify the immutable snapshot at publication. Verify the public website and release marker after activation.

## Testing

- Apply the test pyramid in `.mprlab/POLICY.md`.
- Select a one-off browser check when the task needs evidence from rendering, browser interactions, or browser APIs.
- Prefer Playwright or the repo-standard browser harness.
- Assert rendered state, accessibility-relevant behavior, emitted events, requests, and downloaded artifacts.

## Validation

Use `.mprlab/POLICY.md` for validation.

During the change, run the smallest frontend target that validates the changed contract.

Run the applicable build check when source changes affect generated or shipped assets. Select a browser check when the task needs browser evidence.

## Language Contract

Apply the JavaScript Modules rules in `.mprlab/POLICY.md` together with these browser-specific requirements.

- Components render validated state and emit intent.
- Backend clients own request construction and response validation.
