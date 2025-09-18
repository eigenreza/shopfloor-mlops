# API and model service image (also deployed to the Linux web app as code).
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 SFM_MODEL_DIR=/app/models
WORKDIR /app

# security fixes for the base image's system packages, and current build tools (their bundled
# copies of jaraco.context and wheel are otherwise outdated)
RUN apt-get update && apt-get upgrade -y --no-install-recommends && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir --upgrade pip "setuptools>=84" "wheel>=0.46.2"

COPY pyproject.toml README.md ./
COPY src ./src
COPY contracts ./contracts
COPY prompts ./prompts
COPY docs ./docs
# pip is removed once everything is installed: the service never installs anything at run time,
# and pip carries its own old copy of setuptools code
RUN pip install --no-cache-dir ".[api]" onnxruntime pillow numpy pydantic gunicorn python-multipart \
      "langgraph>=0.4" "langchain-groq>=0.3" "mcp>=1.9" "langchain-mcp-adapters>=0.1" \
 && useradd --create-home --uid 10001 sfm \
 && python -m pip uninstall -y pip \
 && rm -f /usr/local/lib/python3*/ensurepip/_bundled/*.whl

COPY models ./models
USER sfm
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"
CMD ["gunicorn", "-k", "uvicorn.workers.UvicornWorker", "-w", "1", "-b", "0.0.0.0:8000", "sfm.api.main:app"]
