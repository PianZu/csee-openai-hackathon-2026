# The system of the final test: a LangGraph agent that learns rules, and a CP-SAT planner that applies them.
FROM python:3.12-slim

WORKDIR /app
COPY requirements.txt requirements.txt
COPY planner/requirements.txt planner/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY . .

# The final test sets DB_PATH and PORT, mounts the database folder and supplies OPENAI_API_KEY.
ENV DB_PATH=/app/data/db.sqlite
ENV PORT=8000
# The OpenAI model of the agent. Change it here, never put a key into the image.
ENV OPENAI_MODEL=gpt-6-luna
EXPOSE 8000

CMD ["python", "app/server.py"]
