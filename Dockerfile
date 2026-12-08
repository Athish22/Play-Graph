# Hugging Face Spaces (Docker SDK): one container serves the API and the built UI on port 7860.
FROM node:20-slim AS ui
WORKDIR /ui
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
RUN useradd -m -u 1000 user
WORKDIR /app/backend
COPY --chown=user backend/ ./
# editable: the engine reads its queries, core ontology, data and templates from this folder
RUN pip install --no-cache-dir -e . && chown -R user /app/backend
COPY --from=ui --chown=user /ui/dist /app/frontend/dist
USER user
ENV PYTHONPATH=/app/backend \
    STATIC_DIR=/app/frontend/dist \
    WORKSPACES_DIR=/tmp/playgraph/workspaces \
    PLAYGRAPH_EVENTS=/tmp/playgraph/events.nt \
    PLAYGRAPH_TRUST_PROXY=1 \
    PLAYGRAPH_ALLOW_DELETE=0 \
    PLAYGRAPH_PERSISTENT=0
EXPOSE 7860
CMD ["python", "-m", "uvicorn", "playgraph.api:app", "--host", "0.0.0.0", "--port", "7860"]
