# SemiGraph QA API. 모델(Ollama)과 Neo4j는 이 이미지에 넣지 않는다.
FROM python:3.11-slim
WORKDIR /app
COPY pyproject.toml requirements.txt README.md ./
COPY src ./src
RUN pip install --no-cache-dir ".[serve]"
ENV SEMIGRAPH_BACKEND=neo4j
EXPOSE 8000
CMD ["uvicorn", "semigraph.serve.api:app", "--host", "0.0.0.0", "--port", "8000"]
