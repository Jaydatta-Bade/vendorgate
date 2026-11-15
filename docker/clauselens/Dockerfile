# ClauseLens MCP server, built from a local checkout of the clauselens-mcp repo
# (passed as the `clauselens` build context; that repo has no Dockerfile).
# Only the server's source files are copied, so its .env and .git never
# enter the image.
# syntax=docker/dockerfile:1

FROM python:3.13.9-slim-trixie
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin clauselens
WORKDIR /app
COPY --from=clauselens requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY --from=clauselens server.py ratelimit.py schemas.py taxonomy.py prompts.py ./
COPY --from=clauselens tools ./tools
ENV PORT=8000 PYTHONUNBUFFERED=1
USER clauselens
EXPOSE 8000
HEALTHCHECK --interval=5s --timeout=3s --retries=10 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"
CMD ["python", "server.py"]
