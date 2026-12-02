FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . /app/backend
ENV PYTHONPATH=/app/backend
ENV COLDSPAN_DATA=/data
ENV COLDSPAN_PORT=13100
ENV COLDSPAN_FRONTEND=/app/frontend
EXPOSE 13100
CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "13100", "--app-dir", "/app/backend"]
