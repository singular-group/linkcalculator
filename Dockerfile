# Web viewer image. Built and pushed by CI on merges to main:
#   docker build -t linkcalculator . && docker run -p 8000:8000 linkcalculator
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 LINKCALC_CACHE=/cache
WORKDIR /src
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir . && rm -rf /src \
 && mkdir /cache && chown 10001:10001 /cache
WORKDIR /
USER 10001:10001
EXPOSE 8000
ENTRYPOINT ["linkcalculator"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8000"]
