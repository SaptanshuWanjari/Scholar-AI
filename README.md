<p align="center">
  <img src="./assets/readme/hero.svg" width="100%"
       alt="ScholarAI — Local-first AI study assistant. Ingest study materials and generate flashcards, quizzes, revision notes, and practice exams — running entirely on your machine.">
</p>

## What is ScholarAI?

ScholarAI is a **local-first AI study assistant**. It ingests PDFs, Markdown, CSV, and XLSX files into a local vector database, then uses local LLMs via [Ollama](https://ollama.ai) to generate flashcards, quizzes, mindmaps, revision notes, diagrams, and practice exams. Your documents, embeddings, index, and artifacts never leave your machine.

## How it works

Your study materials are chunked, embedded, and indexed in **LanceDB** with hybrid BM25 + vector search. When you ask a question or request a study artifact, ScholarAI retrieves the most relevant material, applies reranking and verification, and generates grounded responses with full source citations. The entire pipeline is built on **LangGraph**, with an interactive execution trace available for every query.

## Features

| Study Tools                                                        | Knowledge & Analytics                                  | Platform                                              |
| ------------------------------------------------------------------ | ------------------------------------------------------ | ----------------------------------------------------- |
| SM-2 spaced repetition flashcards                                  | Hybrid BM25 + vector search with reranking             | Background job queue with restart survival            |
| Auto-generated quizzes with scoring                                | Concept graph with semantic relationships              | Per-provider token tracking and budgets               |
| AI-generated Mermaid diagrams                                      | Prerequisite-based learning paths with mastery scoring | Manual and scheduled LanceDB backups                  |
| Mindmaps and revision notes                                        | Cross-artifact validation and quality scoring          | Plugin system (Excalidraw, PlantUML, cloud providers) |
| PYQ analysis and timed mock exams                                  | LLM-graded subjective answers                          | System health and model availability monitoring       |
| In-browser PDF reader with highlights, bookmarks, and sticky notes | Custom prompt management with enhancement coaching     | Cross-artifact full-text search                       |
| Human-in-the-loop artifact generation workflow                     | LLM-based artifact recommendations                     | Cloud provider auto-fallback to local models          |

## Quick start

### Option 1: Standalone app (recommended)

**Prerequisites:** [Ollama](https://ollama.ai) (for local models).

Download from [GitHub Releases](https://github.com/SaptanshuWanjari/Scholar-AI/releases). No Python, Rust, or Node installation is required.

- **Ubuntu / Debian (`.deb`):** Double-click `ScholarAI-linux-x86_64.deb` (or run `sudo apt install ./ScholarAI-linux-x86_64.deb`) — installs `scholarai` and registers it in your app launcher automatically.
- **Other Linux (`ScholarAI-linux-x86_64`):** `chmod +x ScholarAI-linux-x86_64 && ./ScholarAI-linux-x86_64` (note: browsers strip `+x` on raw Linux downloads; first launch installs to `~/.local/bin/scholarai` and registers `~/.local/share/applications/scholarai.desktop` in your app launcher).
- **macOS (`ScholarAI-darwin-arm64`):** `chmod +x ScholarAI-darwin-arm64 && ./ScholarAI-darwin-arm64` (first launch registers `~/Applications/ScholarAI.app`).
- **Windows (`ScholarAI-windows-amd64.exe`):** Double-click to run (first launch registers a Start Menu shortcut).

ScholarAI starts the local server and opens `http://127.0.0.1:8000` in your browser automatically. Data is stored in `data/` next to the executable. Run with `--uninstall` to remove the launcher entry.

### Option 2: Install from source

**Prerequisites:** [uv](https://docs.astral.sh/uv/getting-started/installation/), [Rust (stable)](https://rustup.rs/), [Node.js 20+](https://nodejs.org/), and [Ollama](https://ollama.ai).

```bash
git clone https://github.com/SaptanshuWanjari/Scholar-AI.git
cd Scholar-AI

# Python deps + release Rust extension
uv sync --group dev
uv run maturin develop --release -m rust/crates/scholar-python/Cargo.toml

# Build frontend
cd frontend && npm ci && npm run build && cd ..

# Launch
uv run scholar serve
```

### Pull local models

```bash
ollama pull qwen3:8b
ollama pull gemma4:12b
ollama pull qwen3-embedding:8b
```

Cloud providers (Gemini, Groq) can be connected during onboarding or from Settings. Open `http://localhost:8000` in your browser.

**Updating:**

```bash
./update.sh   # Linux/macOS — data in data/ is preserved
.\update.ps1  # Windows
```

## Privacy

ScholarAI collects **no telemetry, no analytics, and no user data**. Everything runs locally:

- Documents, embeddings, vector indexes, chat history, and artifacts live in `data/`.
- If you connect a cloud LLM provider, only the prompt text is sent to that provider's API.
- No accounts. No sign-up. Your study data is yours.

## Tech stack

| Backend                     | Frontend                   |
| --------------------------- | -------------------------- |
| Python 3.12, FastAPI, Typer | React 19, Vite, TypeScript |
| Rust (PyO3 + maturin)       | Tailwind CSS, shadcn/ui    |
| LangGraph, LangChain        | Zustand, React Router      |
| LanceDB (vector + BM25)     | Mermaid, Excalidraw        |
| SQLite, SQLAlchemy          |                            |
| Ollama (local LLM)          |                            |

## Development

```bash
# Start Ollama and pull models
ollama serve
ollama pull qwen3:8b
ollama pull gemma4:12b
ollama pull qwen3-embedding:8b

# Backend + Rust extension
uv sync --group dev
uv run maturin develop --release -m rust/crates/scholar-python/Cargo.toml
uv run scholar serve       # API at http://localhost:8000

# Frontend dev server
cd frontend
npm ci
npm run dev                # http://localhost:5173
```

### Tests and checks

```bash
# Rust
cargo fmt --manifest-path rust/Cargo.toml --all -- --check
uv run cargo clippy --manifest-path rust/Cargo.toml --workspace --all-targets -- -D warnings
uv run cargo test --manifest-path rust/Cargo.toml --workspace

# Python
uv run pytest -q

# Frontend unit & E2E (with backend + frontend running)
cd frontend
npm test
npx playwright install chromium
npm run test:e2e
```
