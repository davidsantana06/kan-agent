FROM kan-agent-base

USER root
RUN --mount=type=cache,target=/tmp/.npm npm install -g @openai/codex
RUN mkdir -m 1777 /codex && ln -s /auth/auth.json /codex/auth.json
USER node

ENV CODEX_HOME=/codex SKILLS_AGENT=codex
