"""Escaping for untrusted text (LLM output, transcripts, SOW content) before it is rendered as markdown."""

import re

_MD_SPECIAL = re.compile(r"([\\`*_{}\[\]()#+\-.!|<>~])")


def plain(text) -> str:
    """Escape markdown so the text can never inject links, images, tables or HTML."""
    return _MD_SPECIAL.sub(r"\\\1", str(text))
