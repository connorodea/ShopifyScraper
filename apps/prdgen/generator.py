"""PRD generation — Claude call with prompt caching, pluggable for tests."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from apps.config import get_settings
from apps.logging_setup import get_logger
from apps.prdgen.evidence import EvidencePack
from apps.prdgen.prompts import render_system_prompt, render_user_message

logger = get_logger(__name__)


DEFAULT_PRD_DIR: Final[Path] = Path("data/exports/prds")
DEFAULT_MODEL: Final[str] = "claude-sonnet-4-6"


@dataclass(slots=True)
class GeneratedPRD:
    rank: int
    category_handle: str
    slug: str
    markdown: str
    quote_count: int
    has_build_kickoff: bool
    path: Path | None = None


# A LLM function maps (system_prompt, user_message) → PRD markdown.
LLMFn = Callable[[str, str, str], str]


def call_claude(system_prompt: str, user_message: str, model: str = DEFAULT_MODEL) -> str:
    """Real Claude implementation with prompt caching on the system block."""
    settings = get_settings()
    if not settings.anthropic_api_key:
        raise RuntimeError(
            "ANTHROPIC_API_KEY is not set — pass a mock LLM or set the env var."
        )
    import anthropic

    client = anthropic.Anthropic(api_key=settings.anthropic_api_key)
    response = client.messages.create(
        model=model,
        max_tokens=8000,
        system=[
            {
                "type": "text",
                "text": system_prompt,
                "cache_control": {"type": "ephemeral"},
            }
        ],
        messages=[{"role": "user", "content": user_message}],
    )
    return "".join(
        block.text for block in response.content if getattr(block, "type", None) == "text"
    ).strip()


def _count_blockquote_citations(markdown: str) -> int:
    """Count citation-format blockquotes:
        > "..." — @handle, X stars, YYYY-MM-DD
    The pattern we look for is a `>` line immediately followed by a line
    with an em-dash + @handle.
    """
    pattern = re.compile(r"^>.*\n[> ]*[—-].*@[\w\-]+", re.MULTILINE)
    return len(pattern.findall(markdown))


def _has_build_kickoff(markdown: str) -> bool:
    return bool(re.search(
        r"^##\s+Build kickoff prompt for Claude Code\s*$",
        markdown,
        re.MULTILINE,
    ))


def generate_prd(
    pack: EvidencePack,
    *,
    slug: str,
    llm: LLMFn | None = None,
    model: str = DEFAULT_MODEL,
) -> GeneratedPRD:
    """Generate one PRD from an evidence pack.

    Pass `llm` to substitute the Claude call (used in tests).
    """
    llm = llm or call_claude
    system_prompt = render_system_prompt(returns_overlay=pack.is_returns_disposition_slot)
    user_message = render_user_message(pack)

    markdown = llm(system_prompt, user_message, model)

    quote_count = _count_blockquote_citations(markdown)
    has_kickoff = _has_build_kickoff(markdown)
    logger.info(
        "prd_generated",
        rank=pack.rank,
        category=pack.category_handle,
        chars=len(markdown),
        quote_count=quote_count,
        has_kickoff=has_kickoff,
    )

    return GeneratedPRD(
        rank=pack.rank,
        category_handle=pack.category_handle,
        slug=slug,
        markdown=markdown,
        quote_count=quote_count,
        has_build_kickoff=has_kickoff,
    )


def write_prd_to_disk(
    prd: GeneratedPRD, *, root: Path = DEFAULT_PRD_DIR
) -> Path:
    folder = root / f"{prd.rank:02d}_{prd.slug}"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "PRD.md"
    path.write_text(prd.markdown, encoding="utf-8")
    prd.path = path
    logger.info("prd_written", path=str(path))
    return path
