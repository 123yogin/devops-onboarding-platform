# Tests run inside the build: a failing test means no image.
FROM python:3.13-alpine
WORKDIR /app
COPY app.py test_app.py ./
RUN python -m unittest -v test_app && rm test_app.py
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# numeric non-root user: the platform runs every app as 65532 with a read-only file system
USER 65532:65532
EXPOSE 8080
CMD ["python", "app.py"]
