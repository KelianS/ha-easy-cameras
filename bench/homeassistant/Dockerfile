# Home Assistant, with the Frigate integration a user would install from the Marketplace, and
# V380 Local ready to be: it is not installed as long as it stays in a folder of its own.
ARG HOME_ASSISTANT_VERSION
FROM ghcr.io/home-assistant/home-assistant:${HOME_ASSISTANT_VERSION}
ARG FRIGATE_INTEGRATION_VERSION
ARG V380_LOCAL_VERSION
RUN mkdir -p /config/custom_components/v380_local && cd /tmp \
  && curl --fail --silent --location "https://github.com/blakeblackshear/frigate-hass-integration/archive/refs/tags/v${FRIGATE_INTEGRATION_VERSION}.tar.gz" | tar xz \
  && mv frigate-hass-integration-*/custom_components/frigate /config/custom_components/ \
  && curl --fail --silent --location "https://github.com/KelianS/ha-v380-local/archive/refs/tags/${V380_LOCAL_VERSION}.tar.gz" | tar xz \
  && mv ha-v380-local-*/custom_components/v380_local /config/custom_components/v380_local/released \
  && rm -rf frigate-hass-integration-* ha-v380-local-*
