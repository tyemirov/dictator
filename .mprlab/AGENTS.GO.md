# AGENTS.GO.md

## Scope

This file gives backend rules for Go code. Obey root `AGENTS.md` and `.mprlab/POLICY.md` for shared workflow rules.

## Core Principles

- Reuse existing code first.
- Prefer data structures, registries, and cohesive types instead of branching logic.
- Inject external effects: I/O, network, time, randomness, and OS state.
- Keep core logic pure where practical.
- Accept domain types instead of loose primitives when invariants exist.
- Return errors and wrap them with context.
- Keep public API surface minimal.

## Code Style

- Apply the core naming rule to receivers, loop variables, and type parameters.
- Lift repeated string literals into constants.
- Use GoDoc for exported identifiers.
- No panics in library code.
- Use structured logging when the repo has a logger.
- Propagate `context.Context` through effectful boundaries.

## Persistence

Apply the mandatory schema migrations in `.mprlab/POLICY.md` when a Go module owns persistent tables.

- Use GORM and require `github.com/go-gormigrate/gormigrate/v2` directly. Keep `golang-migrate`, `goose`, and Atlas out of this workflow.
- Have the database owner run GORM `AutoMigrate` with the current models on every initialization. Libraries supply their models and migration steps to that owner.
- Use gormigrate for ordered schema and data changes that need explicit work. Use GORM `Migrator` methods and structured model operations inside each step.
- Order preparation around the data. For example, add a nullable field, backfill existing rows, then enforce a required constraint. Run any prerequisite conversion before `AutoMigrate` would enforce that constraint.
- Keep stable, unique migration IDs in `schema_migrations`. Run pending steps with `Migrate`. Preserve existing IDs and history when adopting an existing database.
- Commit each data change and its history entry together where transactions permit. Otherwise make the step safe to retry after interruption.
- For SQLite table rebuilds that require suspending foreign key enforcement, use a dedicated connection configured before the transaction. Verify foreign key integrity before committing and close that connection before normal operations resume.
- If history is missing, make each step safe on populated tables. Verify the relevant data before marking work complete. Never clear history to force a replay.

## Temporary Diagnostic Programs

- Put diagnostic Go programs in `_scratch/<task-id>/` with one `main` package per directory.
- Obey [Temporary Task Files](POLICY.md#temporary-task-files) for ownership and removal.

## Testing

- Apply the test pyramid in `.mprlab/POLICY.md`.
- Use table-driven unit tests for business cases that share setup and differ in inputs or expected outcomes.
- Select one-off integration tests through HTTP, CLI, or public package entry points when the task needs evidence from real component interactions.
- Use `t.TempDir()` for tests that need filesystem access.
- Exercise the actual preparation path on an empty database and on existing rows. Verify backfills, relationships, and a second run without duplicate changes.
- Test failed steps and retry. Confirm that successful steps stay recorded and failed work remains pending.
- For SQLite table rebuilds, verify parent and child rows. When the repository supports Postgres, select a Postgres migration check.

## Validation

Use `.mprlab/POLICY.md` for validation.

During the change, run the smallest Go target that validates the changed contract.

When these tools are part of the repository contract, `make lint` must include `go vet`, `staticcheck`, and `ineffassign`.

## Language Contract

- Use smart constructors returning `(Type, error)` when a type has invariants.
- Do not export invalid zero-values.
- Wrap errors with `%w`.
- `make lint` must include `go vet`, `staticcheck`, and `ineffassign` when those tools are part of the repo contract.
