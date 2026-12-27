#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
bash bin.test.sh
bash stacks.test.sh
bash reviewers.test.sh
bash setup.test.sh
node --test ./*.test.mjs
if [ ! -d ../runner/node_modules ]; then
  echo "rode: cd runner && npm ci" >&2
  exit 1
fi
node --test '../runner/test/*.test.mjs'
