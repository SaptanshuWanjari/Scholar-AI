# Scholar-AI Engineering Instructions

## Project Context

Scholar-AI is a local-first AI study assistant.

Existing stack:

- Python 3.12
- FastAPI
- Typer
- LangChain
- LangGraph
- SQLAlchemy
- SQLite
- LanceDB
- Ollama
- React + TypeScript

## Mandatory Rules

0. Never write code comments
1. Never perform a full backend rewrite.
2. Never delete existing Python implementations without approval.
3. Never change API contracts without approval.
4. Never modify database schemas without approval.
5. Never replace LanceDB without an approved architecture decision.
6. Never claim performance improvements without benchmarks.
7. Never disable or weaken existing tests to make migration pass.
8. Never silently fall back from an explicitly selected Rust backend.
9. Never introduce unrelated refactoring.
10. Always use paper-ui components for frontend.

## Rust Standards

- Use stable Rust.
- Use Cargo workspaces.
- Keep domain logic independent of PyO3.
- Use Serde for serialization where required.
- Use thiserror for library errors.
- Use anyhow at application boundaries.
- Use tracing for structured diagnostics.
- Avoid unnecessary cloning.
- Avoid unnecessary allocations.
- Avoid unwrap and expect in production paths.
- Avoid unsafe Rust unless explicitly justified.
- Document public APIs.
- Keep dependencies minimal.

## Python-Rust Integration

- Use PyO3 and maturin.
- Keep Python responsible for orchestration.
- Expose batch-oriented interfaces.
- Preserve Python fallback implementations.
- Translate Rust errors into meaningful Python exceptions.
- Do not access Python objects without the GIL.
- Do not hold the GIL during pure Rust CPU-heavy operations unnecessarily.

## Testing Requirements

Every migration must include:

- Rust unit tests.
- Python integration tests.
- Differential tests.
- Edge-case tests.
- Regression tests.
- Release benchmarks.

Required checks:

cargo fmt --all -- --check
cargo clippy --workspace --all-targets -- -D warnings
cargo test --workspace
uv run pytest

## Performance Rules

- Benchmark Python before migration.
- Benchmark Rust using release builds.
- Use identical inputs.
- Record environment and compiler versions.
- Measure integration overhead.
- Record memory usage.
- Never fabricate benchmark results.

## Documentation Requirements

Update relevant documentation whenever architecture or
behavior changes.

Record architectural decisions using ADRs.

Every completed migration must update:

- Migration status
- Module documentation
- Test documentation
- Benchmark report
- Rollback instructions

## Agent Completion Report

Every task must report:

1. Objective
2. Files inspected
3. Files modified
4. Architectural decisions
5. Tests executed
6. Benchmark results
7. Known limitations
8. Rollback instructions
9. Documentation updated

## Definition of Done

A task is complete only when:

- Its acceptance criteria pass.
- Relevant tests pass.
- No existing functionality regresses.
- Performance claims are verified.
- Documentation is updated.
- Changes are ready for human review.
