"""Print the chunk IDs whose text matches a regex: a helper for hand-labelling gold answers.

uv run python scripts/find_chunks.py samples/edge_harborpoint/deal.pdf "3\\.25%|3\\.75%"
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from deal_review.agents.ingestion import ingest

if __name__ == "__main__":
    doc = ingest(Path(sys.argv[1]))
    pattern = re.compile(sys.argv[2], re.I)
    for c in doc.chunks:
        if pattern.search(c.text):
            print(f"{c.chunk_id:22} {c.text[:110]!r}")
