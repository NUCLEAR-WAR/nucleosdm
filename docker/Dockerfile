FROM python:3.12-slim-trixie AS envsubst

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && \
    apt-get install -y --no-install-recommends curl && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/*

# Install go envsubst - needed for config processing
# It is mightier than the default envsubst from gettext
COPY docker/install-go-envsubst.sh /install-go-envsubst.sh
RUN chmod +x /install-go-envsubst.sh && \
    /install-go-envsubst.sh && \
    rm /install-go-envsubst.sh

FROM python:3.12-slim-trixie AS python-venv

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DEBIAN_FRONTEND=noninteractive

# Create nucleosdm folder and install system dependencies for python setuptool + wheels
RUN mkdir -p /opt/nucleosdm && \
    apt-get update && \
    apt-get install -y --no-install-recommends \
        libmariadb-dev \
        libsctp-dev \
        lksctp-tools \
        pkg-config \
        gcc && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/*

# Copy requirements.txt early to have cache hits
COPY requirements.txt /opt/nucleosdm
# Create and activate virtual environment
RUN python3 -m venv /opt/nucleosdm/venv
ENV PATH="/opt/nucleosdm/venv/bin:$PATH"

# Install Python dependencies
RUN pip install --upgrade pip setuptools wheel
RUN pip install --no-cache-dir -r /opt/nucleosdm/requirements.txt

FROM python:3.12-slim-trixie AS nucleosdm-runtime

ARG NUCLEOSDM_SOURCE_URL=https://github.com/NUCLEAR-WAR/nucleosdm
ENV NUCLEOSDM_SOURCE_URL=${NUCLEOSDM_SOURCE_URL}
LABEL org.opencontainers.image.title="NucleoSDM" \
      org.opencontainers.image.source="https://github.com/NUCLEAR-WAR/nucleosdm" \
      org.opencontainers.image.licenses="AGPL-3.0-or-later"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DEBIAN_FRONTEND=noninteractive

# Install system dependencies
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        libmariadb3 \
        libsctp1 \
        lksctp-tools \
        curl \
        netcat-traditional && \
    apt-get clean && \
    rm -rf /var/lib/apt/lists/*

# Copy envsubst from the previous stage
COPY --from=envsubst /usr/local/bin/envsubst /usr/local/bin/envsubst

# Create application user and group
RUN useradd -d /opt/nucleosdm -r -m nucleosdm

# Copy Python virtual environment from the previous stage and set PATH
ENV PATH="/opt/venv/bin:$PATH"
COPY --from=python-venv /opt/nucleosdm/venv /opt/venv

# Copy application code
COPY . /opt/nucleosdm

# Change log directory ownership back to nucleosdm user and delete the docker folder
RUN chown nucleosdm:nucleosdm /opt/nucleosdm/log
VOLUME /opt/nucleosdm/log

# Create a volume for the sqlite database
RUN mkdir /var/lib/nucleosdm && \
    chown nucleosdm:nucleosdm /var/lib/nucleosdm/
VOLUME /var/lib/nucleosdm

# Delete docker folder from the final image. COPY --exclude and dockerignore are not an option here
RUN rm -rf /opt/nucleosdm/docker

# Copy configuration template and processing script
COPY docker/config.yaml /opt/nucleosdm/config.yaml.template
COPY docker/launch-container.sh /opt/nucleosdm/launch-container.sh

# HTTP API
EXPOSE 8080

# Diameter
EXPOSE 3868

# GSUP
EXPOSE 4222

# Metrics
EXPOSE 9191

USER nucleosdm
WORKDIR /opt/nucleosdm/services
CMD ["/opt/nucleosdm/launch-container.sh"]
