# src/configs/constants.py
GROQ_MODEL = "groq/compound"
GROQ_FALLBACK_MODEL = "openai/gpt-oss-20b"
OPENROUTER_MODEL = "openai/gpt-4o-mini"

# NVIDIA-hosted OpenAI-compatible inference models.
# Keep this order aligned with the NVIDIA API model IDs and desired failover order.
DEFAULT_NVIDIA_MODEL = "stepfun-ai/step-5-preview"
NVIDIA_MODEL = DEFAULT_NVIDIA_MODEL

NVIDIA_CASCADE_MODELS = [
    "stepfun-ai/step-5-preview",
    "minimaxai/minimax-m3.1-flash",
    "nvidia/nemotron-3.5-lightning-30b-a3b",
]

# Time in seconds before an active failover model automatically resets to
# the primary NVIDIA model.
MODEL_RESET_COOLDOWN_SECONDS = 3600

GEMINI_MODEL = "gemini-2.5-flash"
