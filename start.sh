#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

# Check if Ollama is running
if ! curl -s http://localhost:11434/api/tags > /dev/null 2>&1; then
    echo "⚠️  Ollama is not running. Please start Ollama with 'ollama serve' before running ScholarAI."
    echo "   Alternatively, enable the SSH proxy in Settings to use a remote Ollama instance."
    echo ""
fi

# Start the backend API server
source .venv/bin/activate
uvicorn scholarai.api.app:app --host 127.0.0.1 --port 8000 --reload
