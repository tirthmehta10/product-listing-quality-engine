import re
from html import unescape
from typing import Optional


HTML_TAG_PATTERN = re.compile(r"<[^>]+>")
WHITESPACE_PATTERN = re.compile(r"\s+")


def clean_text(value: Optional[str]) -> str:
    if not value:
        return ""
    without_tags = HTML_TAG_PATTERN.sub(" ", value)
    return WHITESPACE_PATTERN.sub(" ", unescape(without_tags)).strip()


def word_count(value: Optional[str]) -> int:
    text = clean_text(value)
    if not text:
        return 0
    return len(text.split())

