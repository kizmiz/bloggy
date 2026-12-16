#!/usr/bin/env bash
set -euo pipefail

# Ensure the data volume exists and is writable by the runtime user.
mkdir -p "${BLOGGY_HOME:-/data}"
exec "$@"
