FROM node:22-bookworm-slim
ENV DEBIAN_FRONTEND=noninteractive PATH=/opt/env/bin:$PATH NODE_PATH=/opt/js/node_modules
RUN apt-get update && apt-get install -y --no-install-recommends chromium ffmpeg python3-venv ca-certificates fonts-liberation \
 && rm -rf /var/lib/apt/lists/* && mkdir -p /opt/google/chrome \
 && ln -s /usr/bin/chromium /opt/google/chrome/chrome && python3 -m venv /opt/env
COPY requirements.txt /opt/gameqa/
ENV TIKTOKEN_CACHE_DIR=/opt/tokens
RUN npm install --prefix /opt/js --ignore-scripts --no-audit --no-fund playwright-core@1.55.0 acorn@8.14.1 \
 && pip install --no-cache-dir -r /opt/gameqa/requirements.txt pynacl==1.5.0 \
 && python -c "import tiktoken; tiktoken.get_encoding('o200k_base')" && chmod -R a+rX /opt/tokens
COPY bench.py index.cjs planner.py vision.py /opt/gameqa/
RUN python -m compileall -q /opt/gameqa && node --check /opt/gameqa/index.cjs \
 && node -e "require('playwright-core').chromium.launch({channel:'chrome'}).then(b=>b.close())"
WORKDIR /data
CMD ["python","-u","/opt/gameqa/bench.py"]
