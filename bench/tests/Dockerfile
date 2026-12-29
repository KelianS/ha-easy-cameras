FROM python:3.14-slim AS checks
ENV PYTHONDONTWRITEBYTECODE=1 RUFF_NO_CACHE=true PYTEST_ADDOPTS="-p no:cacheprovider"
# libatomic1: Playwright's driver needs it, and does not ask for it.
RUN apt-get update && apt-get install -y --no-install-recommends git libatomic1 \
  && rm -rf /var/lib/apt/lists/* && git config --system --add safe.directory /repo
WORKDIR /tests
COPY requirements.txt .
RUN pip install --no-cache-dir --root-user-action ignore -r requirements.txt

# With a real browser: what a user does with a finger is played in it.
FROM checks
# Apart: Docker packs both at once.
RUN playwright install-deps chromium && rm -rf /var/lib/apt/lists/*
RUN playwright install --only-shell chromium
COPY *.py ./
CMD ["pytest", "-v"]
