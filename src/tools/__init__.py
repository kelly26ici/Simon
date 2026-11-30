"""Load legacy registry-backed tools and expose native tools to agent assembly."""
from src.tools.tavily import web_search  # noqa: F401
import src.tools.mpesa.tools  # noqa: F401
import src.tools.memory.tools  # noqa: F401
import src.tools.properties.tools  # noqa: F401
import src.tools.schedule_meeting  # noqa: F401
import src.tools.finance  # noqa: F401
import src.tools.support  # noqa: F401
