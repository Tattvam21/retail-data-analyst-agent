# The recipe for two images: "api" (the agents) and "ui" (the web page).

FROM python:3.12-slim AS base
COPY --from=ghcr.io/astral-sh/uv:0.14 /uv /bin/uv
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 PYTHONUNBUFFERED=1 REQUIRE_ACCESS_KEY=1 PATH="/app/.venv/bin:$PATH"
# Run as a normal user, not as the administrator, to limit damage if the app is attacked.
RUN useradd --create-home app && mkdir -p /app /logs && chown app:app /app /logs
USER app
WORKDIR /app
COPY --chown=app:app pyproject.toml uv.lock ./


FROM base AS api
RUN uv sync --locked --no-default-groups --no-cache
# Put the small search model inside the image, so the app does not download it at each start.
RUN python -c "from chromadb.utils.embedding_functions import DefaultEmbeddingFunction as Model; Model()(['hello'])" \
    && rm -f ~/.cache/chroma/onnx_models/*/onnx.tar.gz
COPY --chown=app:app data/generate_data.py data/
COPY --chown=app:app rules rules
COPY --chown=app:app src src
RUN python data/generate_data.py && python src/database/build_database.py && rm -r data/raw
ENV AUDIT_LOG_FILE=/logs/audit_log.jsonl
EXPOSE 8000
HEALTHCHECK --interval=10s --start-period=30s \
    CMD python -c "import urllib.request as u; u.urlopen('http://localhost:8000/health', timeout=3)"
CMD ["uvicorn", "src.api.main:app", "--host", "0.0.0.0", "--port", "8000"]


FROM base AS ui
RUN uv sync --locked --only-group ui --no-cache
COPY --chown=app:app .streamlit .streamlit
COPY --chown=app:app ui ui
EXPOSE 8501
HEALTHCHECK --interval=10s --start-period=30s \
    CMD python -c "import urllib.request as u; u.urlopen('http://localhost:8501/_stcore/health', timeout=3)"
CMD ["streamlit", "run", "ui/app.py", "--server.address", "0.0.0.0", "--server.port", "8501"]
