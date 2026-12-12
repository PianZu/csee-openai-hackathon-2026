# Agnes: the service for the final test. It listens on port 8000.
FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY . .

# The final test sets these variables and mounts the database folder.
ENV DB_PATH=/app/data/db.sqlite
ENV PORT=8000
ENV PYTHONUNBUFFERED=1
EXPOSE 8000

CMD ["python", "-m", "app.main"]
