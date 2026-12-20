#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"

zip -r "dji_telemetry_viewer_src.zip" \
    *.py tests/*.py \
    *.spec requirements.txt README.md \
    .gitignore

echo "Created dji_telemetry_viewer_src.zip"
