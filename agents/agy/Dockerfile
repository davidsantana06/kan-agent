FROM kan-agent-base

USER root
RUN curl -fsSL https://antigravity.google/cli/install.sh -o /tmp/install.sh \
    && bash /tmp/install.sh --dir /usr/local/bin \
    && rm -rf /tmp/install.sh /tmp/.cache
RUN mkdir -m 1777 /tmp/.gemini /tmp/.gemini/antigravity-cli \
    && ln -s /auth/antigravity-oauth-token /tmp/.gemini/antigravity-cli/antigravity-oauth-token
USER node

ENV AGY_CLI_DISABLE_AUTO_UPDATE=true SKILLS_AGENT=antigravity
