"""Load the LLM Guard scanners before the application serves requests."""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def warm_up_scanners() -> None:
    """
    Import both scanner modules and run one scan through each.

    Importing the output scanner loads the PII models, which takes time and
    memory. Doing this at startup keeps that cost out of the first
    investigation, and a missing model or dependency stops the application
    with a clear error instead of failing during the first alert.
    """
    from devops_agent.security.input_scanner import scan_input_text
    from devops_agent.security.output_scanner import scan_output_text

    scan_input_text("startup check", source="startup")
    scan_output_text("startup check")

    logger.info("Security scanners are ready.")


if __name__ == "__main__":
    # Run at image build time to download the models into the image.
    logging.basicConfig(level=logging.INFO)
    warm_up_scanners()