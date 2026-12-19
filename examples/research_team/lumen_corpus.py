"""Two sources about a fictional database, Lumen DB, for the real-model research example.

Every fact is in both sources, worded differently: web articles and the internal docs. So one
researcher should be enough, and removing both should hurt. Used only when
``PRUNE_EXAMPLE_MODEL`` is set.
"""

from __future__ import annotations

import re

WEB = [
    "Review (tech blog): Lumen DB, the database from Northwind Labs, is written in Rust and ships under "
    "the Apache 2.0 licence, so you can use it commercially for free.",
    "Release notes roundup: Lumen DB 3.0 landed in March 2025 with quorum replication alongside the "
    "older async replication mode.",
    "Pricing explained (blog): the Team plan of Lumen Cloud costs $29 per user per month. The free tier "
    "caps you at 100 concurrent connections.",
    "Forum answer: out of the box Lumen listens on port 7420; change it with the port setting.",
    "Discussion thread: the query language is LQL, which feels like SQL. Watch the maximum row size of "
    "64 KB, which trips people up when they store large JSON blobs.",
    "Ops guide (blog post): Lumen keeps automatic backups for 14 days by default. To encrypt data on disk "
    "set encryption.at_rest = true in lumen.toml.",
]

DOCS = [
    "Overview: Lumen DB is developed by Northwind Labs. Implementation language: Rust. Licence: Apache 2.0.",
    "Changelog: version 3.0 (March 2025) added quorum replication. Supported replication modes: async, "
    "quorum.",
    "Plans: Free (max 100 connections), Team ($29 per user per month), Enterprise (contact sales).",
    "Configuration reference: port (default 7420); encryption.at_rest (default false, set true to "
    "encrypt data at rest); backup.retention_days (default 14 days).",
    "Limits: maximum row size 64 KB. Query language: LQL (Lumen Query Language).",
]


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9.]+", text.lower())) - {"the", "a", "is", "of", "in", "and", "what", "how",
                                                          "does", "do", "i", "it", "to", "lumen", "db"}


def search(corpus: list[str], query: str, k: int = 2) -> str:
    """The ``k`` passages sharing the most words with ``query``, joined by blank lines."""
    q = _words(query)
    ranked = sorted(corpus, key=lambda p: len(q & _words(p)), reverse=True)
    return "\n\n".join(ranked[:k])
