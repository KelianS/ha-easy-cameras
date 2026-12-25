# Home Assistant, with the Frigate integration a user would install from the Marketplace.
ARG HOME_ASSISTANT_VERSION
FROM ghcr.io/home-assistant/home-assistant:${HOME_ASSISTANT_VERSION}
ARG FRIGATE_INTEGRATION_VERSION
RUN mkdir -p /config/custom_components && cd /tmp \
  && curl --fail --silent --location "https://github.com/blakeblackshear/frigate-hass-integration/archive/refs/tags/v${FRIGATE_INTEGRATION_VERSION}.tar.gz" | tar xz \
  && mv frigate-hass-integration-*/custom_components/frigate /config/custom_components/ \
  && rm -rf frigate-hass-integration-*
