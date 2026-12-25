FROM python:3.14-alpine
WORKDIR /tests
COPY requirements.txt .
RUN pip install --no-cache-dir --root-user-action ignore -r requirements.txt
COPY *.py ./
CMD ["pytest", "-v", "-p", "no:cacheprovider"]
