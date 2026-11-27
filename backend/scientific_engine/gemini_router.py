"""
Descoberta Dinâmica e Seleção Inteligente do Melhor Modelo Leve Gemini Disponível.
Consulta periodicamente o endpoint oficial /v1beta/models, ordena por geração/capacidade leve
(ex.: gemini-4-hydrogen -> gemini-3.8-flash -> ... -> gemini-3.5-flash-lite) e aplica
cooldown automático (circuit breaker) perante erros HTTP 429 (quota) ou 503 (alta procura).
"""
import re
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

import requests

from .cache import get_cached, set_cached
from .config import GEMINI_API_KEY, GEMINI_MODEL

DISCOVERY_TTL_SECONDS = 3600  # 1 hora em memória
_DISCOVERY_LOCK = threading.Lock()
_COOLDOWN_LOCK = threading.Lock()

_DISCOVERED_MODELS_CACHE: Dict[str, Any] = {
    "models": [],
    "fetched_at": 0.0,
}

# Mapa model_id -> timestamp epoch até ao qual o modelo fica em cooldown
_MODEL_COOLDOWN_UNTIL: Dict[str, float] = {}

DEFAULT_FALLBACK_CHAIN: List[str] = [
    "gemini-4-hydrogen",
    "gemini-flash-latest",
    "gemini-3.8-flash",
    "gemini-3.7-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-flash-lite-latest",
    "gemini-3.1-flash-lite",
    "gemini-3-flash-preview",
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
]

EXCLUDED_TOKENS = (
    "-tts",
    "-image",
    "nano-banana",
    "lyria",
    "robotics",
    "computer-use",
    "transcribe",
    "deep-research",
    "omni",
    "customtools",
    "-pro",
    "antigravity",
    "gemma",
)


def _is_eligible_lightweight_model(model_id: str, methods: List[str]) -> bool:
    """Aceita apenas modelos textuais leves/rápidos da família Gemini com generateContent."""
    mid = model_id.lower().strip()
    if "generateContent" not in (methods or []):
        return False
    if not mid.startswith("gemini-"):
        return False
    if any(tok in mid for tok in EXCLUDED_TOKENS):
        return False
    # Aceita variantes rápidas/leves explícitas ou aliases rolling
    return any(k in mid for k in ("hydrogen", "flash"))


def _rank_lightweight_model(model_id: str) -> Tuple[int, int, int, int]:
    """
    Ordena modelos leves por geração e família:
    - versões mais recentes primeiro (ex.: 4.0 > 3.8 > 3.7 > ... > 2.5)
    - dentro da mesma geração: hydrogen/flash (3) > alias latest (2) > flash-lite (1)
    - estável (1) > preview (0)
    """
    mid = model_id.lower().strip()
    if mid == "gemini-flash-latest":
        return (3, 9, 2, 1)
    if mid == "gemini-flash-lite-latest":
        return (3, 4, 1, 1)

    m = re.match(r"gemini-(\d+)(?:\.(\d+))?-", mid)
    major = int(m.group(1)) if m else 0
    minor = int(m.group(2)) if (m and m.group(2)) else 0

    if "flash-lite" in mid:
        family_rank = 1
    elif "hydrogen" in mid or "flash" in mid:
        family_rank = 3
    else:
        family_rank = 0

    stable_rank = 0 if "preview" in mid else 1
    return (major, minor, family_rank, stable_rank)


def discover_lightweight_models(force_refresh: bool = False) -> List[str]:
    """Obtém e ordena os melhores modelos leves disponíveis na API Gemini com cache TTL."""
    if not GEMINI_API_KEY:
        return list(DEFAULT_FALLBACK_CHAIN)

    now = time.time()
    with _DISCOVERY_LOCK:
        cached_list = _DISCOVERED_MODELS_CACHE.get("models") or []
        fetched_at = _DISCOVERED_MODELS_CACHE.get("fetched_at", 0.0)
        if not force_refresh and cached_list and (now - fetched_at) < DISCOVERY_TTL_SECONDS:
            return list(cached_list)

        # Fallback rápido para cache SQLite se o processo acabou de arrancar
        if not force_refresh and not cached_list:
            disk_cached = get_cached("gemini_models_discovery", "v1beta_lightweight", ttl_days=1)
            if isinstance(disk_cached, list) and disk_cached:
                _DISCOVERED_MODELS_CACHE["models"] = disk_cached
                _DISCOVERED_MODELS_CACHE["fetched_at"] = now - (DISCOVERY_TTL_SECONDS * 0.5)

        try:
            resp = requests.get(
                "https://generativelanguage.googleapis.com/v1beta/models",
                params={"key": GEMINI_API_KEY, "pageSize": 100},
                timeout=8,
            )
            if resp.status_code == 200:
                raw_models = resp.json().get("models", [])
                eligible = []
                for item in raw_models:
                    full_name = item.get("name", "")
                    model_id = full_name.split("/", 1)[-1]
                    methods = item.get("supportedGenerationMethods") or []
                    if _is_eligible_lightweight_model(model_id, methods):
                        eligible.append(model_id)

                if eligible:
                    ranked = sorted(set(eligible), key=_rank_lightweight_model, reverse=True)
                    _DISCOVERED_MODELS_CACHE["models"] = ranked
                    _DISCOVERED_MODELS_CACHE["fetched_at"] = now
                    set_cached("gemini_models_discovery", "v1beta_lightweight", ranked)
                    return list(ranked)
        except Exception:
            pass

        if _DISCOVERED_MODELS_CACHE.get("models"):
            return list(_DISCOVERED_MODELS_CACHE["models"])
        return list(DEFAULT_FALLBACK_CHAIN)


def _mark_cooldown(model_id: str, status_code: Optional[int]) -> None:
    if status_code == 404:
        seconds = 3600.0
    elif status_code == 429:
        seconds = 300.0
    elif status_code in (500, 502, 503, 504):
        seconds = 180.0
    else:
        seconds = 90.0
    with _COOLDOWN_LOCK:
        _MODEL_COOLDOWN_UNTIL[model_id] = time.time() + seconds


def _build_ordered_candidates(force_refresh: bool = False) -> List[str]:
    discovered = discover_lightweight_models(force_refresh=force_refresh)
    chain: List[str] = []

    # Se GEMINI_MODEL não for "auto", respeitar como preferência inicial sem bloquear fallbacks melhores
    env_model = (GEMINI_MODEL or "").strip()
    if env_model and env_model.lower() != "auto":
        chain.append(env_model)

    for m in discovered:
        if m not in chain:
            chain.append(m)

    now = time.time()
    with _COOLDOWN_LOCK:
        healthy = [m for m in chain if _MODEL_COOLDOWN_UNTIL.get(m, 0.0) <= now]
        if healthy:
            return healthy
        # Se todos estiverem em cooldown temporário, ordenar pelo que expira mais cedo
        return sorted(chain, key=lambda m: _MODEL_COOLDOWN_UNTIL.get(m, 0.0))


def call_best_lightweight_gemini(
    prompt: str,
    temperature: float = 0.1,
    json_mode: bool = True,
    timeout: int = 22,
    max_attempts: int = 10,
) -> Tuple[Optional[str], Optional[str]]:
    """
    Executa generateContent usando automaticamente o melhor modelo leve saudável detetado.
    Retorna (texto_resposta, model_id_usado) ou (None, None) se indisponível.
    """
    if not GEMINI_API_KEY:
        return None, None

    candidates = _build_ordered_candidates()[:max_attempts]
    gen_cfg: Dict[str, Any] = {"temperature": temperature}
    if json_mode:
        gen_cfg["responseMimeType"] = "application/json"

    for model_name in candidates:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
        try:
            resp = requests.post(
                url,
                params={"key": GEMINI_API_KEY},
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": gen_cfg,
                },
                timeout=timeout,
            )
            if resp.status_code != 200:
                _mark_cooldown(model_name, resp.status_code)
                continue

            data = resp.json()
            cands = data.get("candidates") or []
            parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
            raw_text = parts[0].get("text", "") if parts else ""
            if raw_text:
                return raw_text, model_name
        except Exception:
            _mark_cooldown(model_name, None)
            continue

    return None, None


def get_router_diagnostics() -> Dict[str, Any]:
    """Devolve o estado atual dos modelos detetados e modelos temporariamente em cooldown."""
    discovered = discover_lightweight_models()
    now = time.time()
    with _COOLDOWN_LOCK:
        active_cooldowns = {
            m: round(until - now, 1)
            for m, until in _MODEL_COOLDOWN_UNTIL.items()
            if until > now
        }
    healthy = [m for m in discovered if m not in active_cooldowns]
    return {
        "top_discovered_model": discovered[0] if discovered else None,
        "next_healthy_model": healthy[0] if healthy else None,
        "discovered_count": len(discovered),
        "active_cooldowns_sec": active_cooldowns,
    }
