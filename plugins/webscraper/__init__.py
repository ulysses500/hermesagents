"""Hermes webscraper plugin — registration."""

from __future__ import annotations

import logging
from pathlib import Path

from . import schemas, tools

logger = logging.getLogger(__name__)

TOOLSET = "webscraper"

_TOOLS = (
    ("scrape_page", schemas.SCRAPE_PAGE, tools.scrape_page),
    ("scrape_extract", schemas.SCRAPE_EXTRACT, tools.scrape_extract),
    ("scrape_smart", schemas.SCRAPE_SMART, tools.scrape_smart),
    ("scrape_job_start", schemas.SCRAPE_JOB_START, tools.scrape_job_start),
    ("scrape_job_status", schemas.SCRAPE_JOB_STATUS, tools.scrape_job_status),
    ("scrape_job_cancel", schemas.SCRAPE_JOB_CANCEL, tools.scrape_job_cancel),
)


def register(ctx) -> None:
    """Called once by the Hermes plugin loader."""
    tools.set_context(ctx)

    for name, schema, handler in _TOOLS:
        ctx.register_tool(name=name, toolset=TOOLSET, schema=schema, handler=handler)

    ctx.register_command(
        "scrape",
        tools.handle_scrape_command,
        description="Preview a page or extract structured data from it",
        args_hint="<url> [| instruction]",
    )

    skills_dir = Path(__file__).parent / "skills"
    register_skill = getattr(ctx, "register_skill", None)
    if callable(register_skill) and skills_dir.exists():
        for child in sorted(skills_dir.iterdir()):
            skill_md = child / "SKILL.md"
            if child.is_dir() and skill_md.exists():
                try:
                    register_skill(child.name, skill_md)
                except Exception as exc:
                    logger.warning("webscraper: could not register skill %s: %s", child.name, exc)

    logger.info("webscraper: registered %d tools and /scrape", len(_TOOLS))


__all__ = ["register"]
