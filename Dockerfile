FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 REPORT_DATA_DIR=/var/lib/report-workbench
WORKDIR /app
COPY pyproject.toml README.md ./
COPY report_workbench ./report_workbench
RUN pip install --no-cache-dir .
RUN useradd --system --uid 10001 app && mkdir -p /var/lib/report-workbench && chown app:app /var/lib/report-workbench
USER app
EXPOSE 8767
VOLUME ["/var/lib/report-workbench"]
CMD ["uvicorn", "report_workbench.app:app", "--host", "0.0.0.0", "--port", "8767"]
