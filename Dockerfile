# Coach Mike for a server: the dashboard and the Discord coach in one container.
# Everything personal (data/, profiles/ and .env) lives in /coach, which docker-compose.yml keeps on the server.
FROM python:3.13-slim

RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl tzdata && rm -rf /var/lib/apt/lists/*

# Claude Code, to talk with Coach Mike on your Claude subscription. Leave it out with: --build-arg CLAUDE_CODE=0
ARG CLAUDE_CODE=1
RUN if [ "$CLAUDE_CODE" = "1" ]; then \
      mkdir -p /opt/claude && curl -fsSL https://claude.ai/install.sh -o /tmp/install.sh && HOME=/opt/claude bash /tmp/install.sh \
      && rm /tmp/install.sh && chmod -R a+rX /opt/claude && ln -s /opt/claude/.local/bin/claude /usr/local/bin/claude; \
    fi

WORKDIR /src
COPY pyproject.toml README.md LICENSE ./
COPY coach_mike ./coach_mike
RUN pip install --no-cache-dir . && rm -rf /src

# Claude Code keeps its sign-in in the home folder, so that's kept on the server too.
ENV HOME=/coach DISABLE_AUTOUPDATER=1 PYTHONUNBUFFERED=1
RUN mkdir /coach && chown 1000:1000 /coach
WORKDIR /coach
VOLUME /coach
USER 1000:1000

EXPOSE 8765
STOPSIGNAL SIGINT
HEALTHCHECK --interval=1m --timeout=10s --start-period=20s \
  CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8765/logo.png', timeout=5)"]
CMD ["coach-mike", "serve", "--no-browser", "--host", "0.0.0.0"]
