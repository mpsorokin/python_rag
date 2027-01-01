"""One tokenizer measures every chunk, whatever embedding model is used."""

import math
from functools import lru_cache

import tiktoken


@lru_cache(maxsize=1)
def get_encoding() -> tiktoken.Encoding:
    return tiktoken.get_encoding("cl100k_base")


def encode(text: str) -> list[int]:
    # Document text may contain markers such as <|endoftext|>. Treat them as plain text.
    return get_encoding().encode_ordinary(text)


def count_tokens(text: str) -> int:
    return len(encode(text))


# Language models use their own tokenizers, so prompt sizes are estimated with a margin.
ESTIMATE_MARGIN = 1.1


def estimate_tokens(text: str) -> int:
    return math.ceil(count_tokens(text) * ESTIMATE_MARGIN)


def token_offsets(text: str) -> list[int]:
    """Index of the character where each token starts, followed by the text length."""
    _, offsets = get_encoding().decode_with_offsets(encode(text))
    return [*offsets, len(text)]
