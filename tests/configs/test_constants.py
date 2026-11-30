"""Tests for src/configs/constants.py."""

from src.configs.constants import (
    GROQ_MODEL, GROQ_FALLBACK_MODEL, OPENROUTER_MODEL,
    NVIDIA_MODEL, DEFAULT_NVIDIA_MODEL, NVIDIA_CASCADE_MODELS, GEMINI_MODEL,
)


def test_provider_models_are_nonempty_strings():
    for model in (GROQ_MODEL, GROQ_FALLBACK_MODEL, OPENROUTER_MODEL, NVIDIA_MODEL, GEMINI_MODEL):
        assert isinstance(model, str) and model.strip()


def test_nvidia_model_has_no_provider_routing_prefix():
    assert not NVIDIA_MODEL.startswith("nvidia_nim/")


def test_step_5_preview_is_primary():
    assert DEFAULT_NVIDIA_MODEL == "stepfun-ai/step-5-preview"
    assert NVIDIA_MODEL == DEFAULT_NVIDIA_MODEL


def test_nvidia_cascade_order_and_exact_model_ids():
    assert NVIDIA_CASCADE_MODELS == [
        "stepfun-ai/step-5-preview",
        "minimaxai/minimax-m3.1-flash",
        "nvidia/nemotron-3.5-lightning-30b-a3b",
    ]
