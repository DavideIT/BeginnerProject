#!/bin/bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
if [[ $1 == web ]]; then
  if [[ ${2:-} != deep ]]; then
    (sudo apt-get update -qq && sudo apt-get -y -qq install ffmpeg >/dev/null) &
    aptpid=$!
    npm install --prefix "$RUNNER_TEMP/tools" --ignore-scripts --no-audit --no-fund playwright-core@1.55.0 acorn@8.14.1 >/dev/null &
    npmpid=$!
    python3 -m pip install -q -r qa-kit/requirements.txt
    python3 -c 'import tiktoken; tiktoken.get_encoding("o200k_base")'
    wait "$aptpid"
    wait "$npmpid"
  fi
  if [[ ${2:-} == quick ]]; then exit 0; fi
  if python3 -m pip install -q --index-url https://download.pytorch.org/whl/cpu torch==2.6.0 torchvision==0.21.0; then
    python3 -m pip install -q lpips==0.1.4 || echo "::warning::LPIPS unavailable"
  fi
else
  bash qa-kit/android.sh "$1"
fi
