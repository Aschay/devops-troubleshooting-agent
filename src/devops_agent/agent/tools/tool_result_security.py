
from __future__ import annotations

import json
import logging
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import ToolMessage

from devops_agent.security.input_scanner import scan_input_text

logger = logging.getLogger(__name__)


class SecretsRedactionMiddleware(AgentMiddleware):
    """Redact secrets from tool results before they reach the LLM."""

    async def awrap_tool_call(
        self,
        request: Any,
        handler: Any,
    ) -> Any:
        result = await handler(request)

        if not isinstance(result, ToolMessage):
            return result

        content = result.content

        if not isinstance(content, str):
            content = json.dumps(
                content,
                ensure_ascii=False,
                default=str,
            )

        tool_name = request.tool_call["name"]

        try:
            sanitized_content = scan_input_text(
                content,
                source=f"tool:{tool_name}",
            )
        except Exception:
            logger.exception(
                "Security scanning failed for tool %s",
                tool_name,
            )

            return result.model_copy(
                update={
                    "content": (
                        "[Tool result withheld: security scanning failed.]"
                    )
                }
            )

        return result.model_copy(
            update={"content": sanitized_content}
        )
