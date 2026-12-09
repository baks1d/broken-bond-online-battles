FROM python:3.12-alpine
WORKDIR /app
COPY roam_server.py ./
EXPOSE 7777/udp
ENTRYPOINT ["python", "roam_server.py", "--bind", "0.0.0.0", "--port", "7777", "-v"]
