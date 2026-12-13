FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    ANONYMIZED_TELEMETRY=FALSE \
    HOME=/root

RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md LICENSE ./
COPY foreman ./foreman
COPY data ./data
COPY .streamlit ./.streamlit
RUN pip install --no-cache-dir .
RUN python -c "from chromadb.utils.embedding_functions import ONNXMiniLM_L6_V2; ONNXMiniLM_L6_V2()(['vpn'])"

EXPOSE 8000 8501
CMD ["uvicorn", "foreman.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
