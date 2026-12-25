FROM python:3.14-alpine
ENV PYTHONDONTWRITEBYTECODE=1 RUFF_NO_CACHE=true PYTEST_ADDOPTS="-p no:cacheprovider"
RUN apk add --no-cache git && git config --system --add safe.directory /repo
WORKDIR /tests
COPY requirements.txt .
RUN pip install --no-cache-dir --root-user-action ignore -r requirements.txt
COPY *.py ./
CMD ["pytest", "-v", "--cucumberjson=/results/scenarios.json"]
