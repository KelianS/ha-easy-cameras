# The image of the tests, on a system where a real browser runs.
FROM python:3.14-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS="-p no:cacheprovider"
WORKDIR /tests
COPY requirements.txt .
# libatomic1: Playwright's driver needs it, and does not ask for it.
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
  && pip install --no-cache-dir --root-user-action ignore -r requirements.txt playwright==1.66.1
# Apart: Docker packs the three at once.
RUN playwright install-deps chromium && rm -rf /var/lib/apt/lists/*
RUN playwright install --only-shell chromium
COPY *.py ./
CMD ["pytest", "-q", "screens.py"]
