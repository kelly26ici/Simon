"""Native staff-only property creation tool with trusted runtime authorization."""

from typing import Any

from langchain.tools import ToolRuntime, tool
from loguru import logger

from src.tools.properties.schemas import CreatePropertySchema
from src.tools.properties.tools import _create_property
from src.tools.runtime_context import SimonAgentContext


def _is_staff_actor(context: Any) -> bool:
    """Return whether trusted runtime context authorizes staff listing writes."""
    return isinstance(context, dict) and context.get("actor_role") == "staff"


@tool(args_schema=CreatePropertySchema)
async def create_property(runtime: ToolRuntime[SimonAgentContext], **kwargs: Any) -> dict[str, Any]:
    """Create or update a property listing.

    This tool is available only to authenticated staff. Authorization is read
    from trusted runtime context, never from model input.
    """
    if not _is_staff_actor(runtime.context):
        logger.warning("Rejected create_property call without staff runtime authorization.")
        return {
            "error": "Property creation is restricted to authenticated staff.",
            "error_type": "forbidden",
            "retry_useful": False,
        }

    payload = CreatePropertySchema.model_validate(kwargs)
    return await _create_property(payload)
