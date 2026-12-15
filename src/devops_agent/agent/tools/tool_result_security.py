from __future__ import annotations

import json
import logging
from typing import Any

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import ToolMessage
from llm_guard.input_scanners import Secrets

logger = logging.getLogger(__name__)


class SecretsRedactionMiddleware(AgentMiddleware):
    """Redact detected secrets from tool results before they reach the LLM."""

    def __init__(self) -> None:
        super().__init__()
        self.scanner = Secrets(
            redact_mode=Secrets.REDACT_ALL,
        )

    async def awrap_tool_call(self, request: Any, handler: Any) -> ToolMessage:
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
            sanitized_content, is_valid, risk_score = self.scanner.scan(
                content
            )
        except Exception:
            logger.exception(
                "Secret scanning failed for tool %s",
                tool_name,
            )

            return result.model_copy(
                update={
                    "content": (
                        "[Tool result withheld: secret scanning failed.]"
                    )
                }
            )

        if not is_valid:
            logger.warning(
                "Secrets detected and redacted in tool result from %s "
                "(risk_score=%s)",
                tool_name,
                risk_score,
            )

        return result.model_copy(
            update={"content": sanitized_content}
        )