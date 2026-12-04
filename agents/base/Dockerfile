FROM node:24-trixie-slim

RUN --mount=type=cache,target=/var/cache/apt,sharing=locked \
    --mount=type=cache,target=/var/lib/apt,sharing=locked \
    apt-get update && apt-get install -y --no-install-recommends ca-certificates curl git python3 python3-venv zip

RUN --mount=type=cache,target=/root/.npm npm install -g skills

ENV HOME=/tmp
WORKDIR /tmp
USER node
