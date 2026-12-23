"""User-facing settings + available-model listing.

UI settings are persisted to ``data/ui_settings.json`` (separate from the
TOML app config). Model lists come from the live Ollama server when reachable,
falling back to the configured tags.
"""

from __future__ import annotations

import json
import shutil
import logging

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import scholarai.llm
from scholarai.api.schemas import EmbeddingStatusOut, ModelsList, SettingsOut, SettingsPatch
from scholarai.config import get_settings
from scholarai.storage import get_engine
from scholarai.storage import get_session
from scholarai.storage.models import Document

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["settings"])


def _settings_file():
    return get_settings().paths.resolved_data_dir() / "ui_settings.json"


def _defaults() -> dict:
    s = get_settings()
    routing = s.models.routing
    
    # When proxy is enabled, try to get embedding model from proxy models list
    embedding_model = s.models.embedding
    try:
        from scholarai.api.routers.settings import _load as load_settings
        ui = load_settings()
        use_proxy = ui.get("useOllamaProxy", s.ollama.use_proxy)
        if use_proxy:
            # Use the same logic as list_models to get embedding models
            ollama_base_url = s.ollama.proxy_url if use_proxy else s.ollama.base_url
            installed = []
            try:
                import httpx
                resp = httpx.get(f"{ollama_base_url}/api/tags", timeout=3.0)
                resp.raise_for_status()
                installed = [m["name"] for m in resp.json().get("models", [])]
            except Exception:
                pass
            
            embed_models = [m for m in installed if "embed" in m.lower()]
            # Use the first embedding model from proxy if available
            if embed_models:
                embedding_model = embed_models[0]
    except Exception:
        pass
    
    # When proxy is enabled, try to get vision model from proxy models list
    vision_model = s.models.vision
    try:
        from scholarai.api.routers.settings import _load as load_settings
        ui = load_settings()
        use_proxy = ui.get("useOllamaProxy", s.ollama.use_proxy)
        if use_proxy:
            ollama_base_url = s.ollama.proxy_url if use_proxy else s.ollama.base_url
            installed = []
            try:
                import httpx
                resp = httpx.get(f"{ollama_base_url}/api/tags", timeout=3.0)
                resp.raise_for_status()
                installed = [m["name"] for m in resp.json().get("models", [])]
            except Exception:
                pass
            
            _vision_hints = ("vl", "vision", "llava", "moondream", "minicpm", "bakllava", "gemma3")
            vision_models = [m for m in installed if any(h in m.lower() for h in _vision_hints)]
            # Use first vision model from proxy if available, otherwise use first available model
            if vision_models:
                vision_model = vision_models[0]
            elif installed:
                # Fallback to first available model if no vision-specific models found
                vision_model = installed[0]
    except Exception:
        pass
    
    # When proxy is enabled, use first available model for fast/reasoning
    default_model = routing.get("quick_qa") or next(iter(routing.values()), "")
    fast_model = routing.get("quick_qa", default_model)
    reasoning_model = routing.get("deep_analysis", default_model)
    try:
        from scholarai.api.routers.settings import _load as load_settings
        ui = load_settings()
        use_proxy = ui.get("useOllamaProxy", s.ollama.use_proxy)
        if use_proxy:
            ollama_base_url = s.ollama.proxy_url if use_proxy else s.ollama.base_url
            installed = []
            try:
                import httpx
                resp = httpx.get(f"{ollama_base_url}/api/tags", timeout=3.0)
                resp.raise_for_status()
                installed = [m["name"] for m in resp.json().get("models", [])]
            except Exception:
                pass
            
            chat_models = [m for m in installed if "embed" not in m.lower()]
            if chat_models:
                fast_model = chat_models[0]
                reasoning_model = chat_models[0]
    except Exception:
        pass
    
    return {
        "name": "",
        "fastModel": fast_model,
        "reasoningModel": reasoning_model,
        "embeddingModel": embedding_model,
        "visionModel": vision_model,
        "temperature": 0.4,
        "topK": s.retrieval.top_k,
        "similarityThreshold": round(1.0 - s.retrieval.max_distance, 2),
        "streaming": True,
        "citationsInline": True,
        "accent": "violet",
        "density": "comfortable",
        "industry": "",
        "role": "",
        "goals": "",
        "interests": "",
        "learningPreferences": "",
        "ragMode": "fallback",
        "usePromptEnhancer": True,
        "maxConcurrent": s.ingest.max_concurrent,
        "useOllamaProxy": False,
    }


import functools

@functools.lru_cache(maxsize=1)
def _load() -> dict:
    data = _defaults()
    path = _settings_file()
    if path.exists():
        try:
            data.update(json.loads(path.read_text()))
        except (json.JSONDecodeError, OSError):
            pass
    return data


@router.get("/settings", response_model=SettingsOut)
def get_ui_settings() -> SettingsOut:
    return SettingsOut(**_load())


@router.put("/settings", response_model=SettingsOut)
def update_ui_settings(patch: SettingsPatch) -> SettingsOut:
    current = _load()
    patch_dict = patch.model_dump(exclude_unset=True)
    current.update(patch_dict)
    _settings_file().write_text(json.dumps(current, indent=2))
    _load.cache_clear()
    
    # Invalidate LLM cache if tags changed
    import scholarai.llm
    if hasattr(scholarai.llm._get_llm_cached, "cache_clear"):
        scholarai.llm._get_llm_cached.cache_clear()

    if "maxConcurrent" in patch_dict:
        from scholarai.api.worker_pool import start_pool, stop_pool
        stop_pool()
        start_pool(patch_dict["maxConcurrent"])

    return SettingsOut(**current)


@router.get("/models/list", response_model=ModelsList)
def list_models() -> ModelsList:
    s = get_settings()
    # Use UI settings for useOllamaProxy if available, otherwise use TOML config
    from scholarai.api.routers.settings import _load as load_settings
    ui = load_settings()
    use_proxy = ui.get("useOllamaProxy", s.ollama.use_proxy)
    # Use proxy URL if enabled, otherwise use local Ollama URL
    ollama_base_url = s.ollama.proxy_url if use_proxy else s.ollama.base_url
    installed: list[str] = []
    try:
        resp = httpx.get(f"{ollama_base_url}/api/tags", timeout=3.0)
        resp.raise_for_status()
        installed = [m["name"] for m in resp.json().get("models", [])]
    except (httpx.HTTPError, KeyError, ValueError):
        installed = []

    if not installed:
        # Fall back to whatever the routing table references.
        installed = sorted({*s.models.routing.values(), s.models.embedding})

    chat_models = [m for m in installed if "embed" not in m.lower()]
    embed_models = [m for m in installed if "embed" in m.lower()]
    if not chat_models:
        chat_models = installed
    if not embed_models:
        # Fall back to configured embedding model if none found
        embed_models = [s.models.embedding]

    # Heuristic: surface likely vision-capable tags first, but allow any chat
    # model so users running a custom multimodal build can still pick it.
    _vision_hints = ("vl", "vision", "llava", "moondream", "minicpm", "bakllava", "gemma3")
    vision_models = [m for m in chat_models if any(h in m.lower() for h in _vision_hints)]
    # Always include the configured vision tag, then the rest as fallback.
    ordered = vision_models + [m for m in chat_models if m not in vision_models]
    if s.models.vision not in ordered:
        ordered.insert(0, s.models.vision)

    return ModelsList(
        fastModels=chat_models,
        reasoningModels=chat_models,
        embeddingModels=embed_models,
        visionModels=ordered,
    )
@router.get("/embedding/status", response_model=EmbeddingStatusOut)
def embedding_status() -> EmbeddingStatusOut:
    current = scholarai.llm._active_embedding_model()
    session = get_session()
    try:
        last = (
            session.query(Document)
            .filter(Document.embedding_model.isnot(None))
            .order_by(Document.indexed_at.desc())
            .first()
        )
    finally:
        session.close()

    stored_model = last.embedding_model if last else None
    stored_dim = last.embedding_dimension if last else None
    doc_count = 0
    chunk_count = 0
    if stored_model:
        doc_count = last.id  # not accurate, but we'll count properly
    # Count docs properly
    session = get_session()
    try:
        doc_count = session.query(Document).filter(Document.is_deleted.is_(False)).count()
    finally:
        session.close()
    # Count LanceDB chunks
    try:
        from scholarai.storage.vectors import _db, _has_table, TABLE_NAME
        if _has_table():
            tbl = _db().open_table(TABLE_NAME)
            try:
                chunk_count = tbl.count_rows()
            except Exception:
                chunk_count = 0
        else:
            chunk_count = 0
    except Exception:
        chunk_count = 0

    mismatch = bool(stored_model and stored_model != current)
    est = ""
    if mismatch and chunk_count:
        mins = max(1, chunk_count // 40)
        est = f"~{mins} min{'s' if mins > 1 else ''}"

    # Get current dimension by doing a test embedding
    cur_dim = 0
    if mismatch:
        try:
            emb = scholarai.llm.get_embeddings()
            cur_dim = len(emb.embed_query("test"))
        except Exception:
            cur_dim = 0

    return EmbeddingStatusOut(
        currentModel=current,
        storedModel=stored_model,
        storedDimension=stored_dim,
        currentDimension=cur_dim,
        mismatch=mismatch,
        documentCount=doc_count,
        chunkCount=chunk_count,
        estimatedReindexTime=est,
    )


from scholarai.storage import reset_engine, init_db

class NukeRequest(BaseModel):
    confirm: str

@router.delete("/settings/nuke")
def nuke_data(req: NukeRequest):
    if req.confirm != "DELETE_ALL_DATA":
        raise HTTPException(status_code=400, detail="Confirmation string mismatch")
    s = get_settings()
    data_dir = s.paths.resolved_data_dir()
    
    # Close any open DB connections to release file locks
    reset_engine()
    
    try:
        if data_dir.exists():
            shutil.rmtree(data_dir.as_posix(), ignore_errors=True)
            data_dir.mkdir(parents=True, exist_ok=True)
        init_db()
        _load.cache_clear()
        return {"status": "nuked"}
    except Exception as e:
        logger.error(f"Failed to nuke data: {e}")
        return {"status": "error", "message": str(e)}

@router.get("/system/health")
def system_health() -> dict:
    s = get_settings()
    # Use UI settings for useOllamaProxy if available, otherwise use TOML config
    from scholarai.api.routers.settings import _load as load_settings
    ui = load_settings()
    use_proxy = ui.get("useOllamaProxy", s.ollama.use_proxy)
    # Use proxy URL if enabled, otherwise use local Ollama URL
    ollama_base_url = s.ollama.proxy_url if use_proxy else s.ollama.base_url
    
    res = {
        "reasoning": "Missing",
        "vision": "Missing",
        "embedding": "Missing",
        "ocr": "Ready" if s.ingest.ocr_enabled else "Disabled"
    }
    
    try:
        resp = httpx.get(f"{ollama_base_url}/api/tags", timeout=3.0)
        if resp.status_code == 200:
            installed = [m["name"] for m in resp.json().get("models", [])]
            if ui.get("reasoningModel") in installed:
                res["reasoning"] = "Ready"
            if ui.get("visionModel") in installed:
                res["vision"] = "Ready"
            if ui.get("embeddingModel") in installed:
                res["embedding"] = "Ready"
    except Exception:
        pass
        
    return res
