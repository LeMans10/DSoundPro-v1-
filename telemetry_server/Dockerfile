# DSoundPro Telemetry Server (GlitchTip self-hosted image)
# Publicable en GitHub Container Registry (GHCR) para despliegue 1-comando en VPS.
FROM glitchtip/glitchtip:latest

LABEL org.opencontainers.image.title="DSoundPro Telemetry (GlitchTip)" \
      org.opencontainers.image.description="Servidor de telemetría y error tracking autoalojado compatible con Sentry SDK para DSoundPro" \
      org.opencontainers.image.licenses="MIT"

ENV PYTHONUNBUFFERED=1 \
    PORT=8000 \
    GLITCHTIP_MAX_EVENT_LIFE_DAYS=30 \
    ENABLE_ORGANIZATION_CREATION=False

EXPOSE 8000
