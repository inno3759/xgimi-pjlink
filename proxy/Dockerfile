FROM python:3.13-alpine
LABEL org.opencontainers.image.source="https://github.com/inno3759/xgimi-pjlink" \
      org.opencontainers.image.description="PJLink translation proxy for XGIMI projectors (beta PJLink firmware)" \
      org.opencontainers.image.licenses="MIT"
COPY pjlink_proxy.py /app/pjlink_proxy.py
USER nobody
ENV PYTHONUNBUFFERED=1 LISTEN_PORT=4352
EXPOSE 4352
ENTRYPOINT ["python", "/app/pjlink_proxy.py"]
