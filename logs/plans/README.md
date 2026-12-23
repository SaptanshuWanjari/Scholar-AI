# ScholarAI Fix Plans (Per-Agent)

Source report: [e2e_debug_report.md](../e2e_debug_report.md)

## Agent Workstreams (Non-Overlapping File Scopes)

| Agent | Plan | Owned Files | Depends On |
| :--- | :--- | :--- | :--- |
| Agent 1 | [agent_1_config_and_tests.md](./agent_1_config_and_tests.md) | `config/default.toml`, `scholarai/config.py`, `tests/` | None (run first or parallel; re-run full `pytest` after Agents 2-4 finish) |
| Agent 2 | [agent_2_db_storage.md](./agent_2_db_storage.md) | `scholarai/storage/`, `scholarai/api/activity_service.py`, `scholarai/api/knowledge_service.py`, `scholarai/api/export_service.py` | None |
| Agent 3 | [agent_3_rag_ingest.md](./agent_3_rag_ingest.md) | `scholarai/ingest/`, `scholarai/rag/`, `scholarai/llm/`, `scholarai/api/rag_service.py` | Agent 1 (`config.py` if moving UI settings loader) |
| Agent 4 | [agent_4_backend_api.md](./agent_4_backend_api.md) | `scholarai/api/app.py`, `scholarai/api/routers/ask.py`, `scholarai/api/routers/settings.py` | None |
| Agent 5 | [agent_5_frontend.md](./agent_5_frontend.md) | `frontend/src/`, `frontend/package.json` | None |

## Kickoff Template (poteto-mode)

Every spawned agent MUST start its prompt with:

```text
Read /home/saptanshu/.gemini/config/plugins/pstack/skills/poteto-mode/worker.md before anything else.

Goal: <goal from plan>
Plan: logs/plans/<plan_file>.md
```

## Final E2E Gate (After All 5 Agents Finish)

1. `uv run pytest --tb=short -q` (0 collection errors, 0 unexpected failures).
2. `cd frontend && npx tsc --noEmit && npm run build`.
3. Live server check (`ollama serve` + `uvicorn scholarai.api.app:app`):
   - `GET /api/health` -> `embed_available: true`.
   - `GET /api/nonexistent-route-404-check` -> `404` JSON (not `200` HTML).
   - `POST /api/courses` -> `POST /api/documents/upload` -> `GET /api/jobs/{id}` (`completed`) -> `POST /api/ask` (`200` grounded answer) -> `DELETE /api/courses/{id}` (`204`).
