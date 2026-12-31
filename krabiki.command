#!/bin/bash
# macOS: double-click launcher (Finder runs .command in Terminal).
DIR="$(cd "$(dirname "$0")" && pwd)"
exec /bin/bash "$DIR/krabiki.sh" "$@"
