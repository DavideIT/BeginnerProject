#!/usr/bin/env bash
set -euo pipefail
stage="$RUNNER_TEMP/context"
mkdir -p "$stage/bin"
cd "$stage"
curl -fsSL --retry 3 'https://github.com/rtk-ai/rtk/releases/download/v1.4.0/rtk-oss-x86_64-unknown-linux-musl.tar.gz' -o rtk.tar.gz
echo '73a40ba6c7a1c4d2dc92f59976dfb043203e52d714d20efc906297a254a7a838  rtk.tar.gz' | sha256sum -c -
tar xzf rtk.tar.gz
tool=$(find . -type f \( -name rtk -o -name rtk-oss \) | head -1)
install -m 755 "$tool" bin/rtk
echo "$stage/bin" >> "$GITHUB_PATH"
bin/rtk --version
curl -fsSL --retry 3 'https://github.com/headroomlabs-ai/headroom/releases/download/v0.46.0/headroom_ai-0.46.0-cp310-abi3-manylinux_2_28_x86_64.whl' -o 'headroom_ai-0.46.0-cp310-abi3-manylinux_2_28_x86_64.whl'
echo '1302146234c4f8ba4c533b3d70bcfc200ecbf001d7197563545d77ed443c574c  headroom_ai-0.46.0-cp310-abi3-manylinux_2_28_x86_64.whl' | sha256sum -c -
python3 -m pip install -q './headroom_ai-0.46.0-cp310-abi3-manylinux_2_28_x86_64.whl' tiktoken==0.11.0
python3 -c 'import tiktoken; tiktoken.get_encoding("o200k_base")'
