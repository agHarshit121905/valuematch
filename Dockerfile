# ValueMatch — container image
# Small, production-ish image for the FastAPI + WebSocket server.

FROM python:3.12-slim

# Don't buffer stdout/stderr (so logs show up immediately), no .pyc files.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Install dependencies first so this layer is cached unless requirements change.
COPY requirements.txt .
RUN pip install -r requirements.txt

# Copy the application code.
COPY app/ ./app/
COPY data/ ./data/
COPY static/ ./static/

# Run as a non-root user for safety.
RUN useradd --create-home --uid 10001 appuser \
    && chown -R appuser:appuser /app
USER appuser

# The app binds to $PORT (Render/Fly set this); default to 8000 locally.
ENV PORT=8000
EXPOSE 8000

# Shell form so $PORT is expanded at runtime.
CMD uvicorn app.main:app --host 0.0.0.0 --port ${PORT}
