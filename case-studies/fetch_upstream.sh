#!/usr/bin/env bash
# Fetch the public repos the case studies audit, at pinned commits, into case-studies/_upstream/.
# Their code is not copied into this repo: each audit loads it from here, unchanged.
set -euo pipefail
cd "$(dirname "$0")"
CREWAI_EXAMPLES_SHA=da94a91e691e1cf5b3151416bb15b5b62729bea8
dest=_upstream/crewAI-examples
if [ ! -d "$dest/.git" ]; then
  git init -q "$dest"
  git -C "$dest" remote add origin https://github.com/crewAIInc/crewAI-examples.git
fi
git -C "$dest" fetch -q --depth 1 origin "$CREWAI_EXAMPLES_SHA"
git -C "$dest" checkout -q --detach FETCH_HEAD
echo "crewAI-examples at $(git -C "$dest" rev-parse --short HEAD)"
