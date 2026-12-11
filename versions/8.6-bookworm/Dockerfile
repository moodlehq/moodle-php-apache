# The base image for the PHP Apache setup.
ARG BASE_IMAGE=php:8.6-apache-bookworm

# Stage 1: Grab the official Node.js binaries
FROM node:22-bookworm-slim AS node22
FROM node:24-bookworm-slim AS node24
FROM node:26-bookworm-slim AS node26

# Stage 2: Start from the official PHP image
FROM ${BASE_IMAGE}

# So we can use it anywhere for conditional stuff. Keeping BC with old (non-buildkit, builders)
ARG TARGETPLATFORM
ENV TARGETPLATFORM=${TARGETPLATFORM:-linux/amd64}
RUN echo "Building for ${TARGETPLATFORM}"

# Copy Node.js binaries and modules from the respective stages.
RUN mkdir -p /usr/local/node22/bin
COPY --from=node22 /usr/local/bin/node /usr/local/node22/bin
COPY --from=node22 /usr/local/lib/node_modules /usr/local/node22/lib/node_modules
RUN  ln -s /usr/local/node22/lib/node_modules/npm/bin/npm-cli.js /usr/local/node22/bin/npm && \
    ln -s /usr/local/node22/lib/node_modules/npm/bin/npx-cli.js /usr/local/node22/bin/npx

RUN mkdir -p /usr/local/node24/bin
COPY --from=node24 /usr/local/bin/node /usr/local/node24/bin
COPY --from=node24 /usr/local/lib/node_modules /usr/local/node24/lib/node_modules
RUN  ln -s /usr/local/node24/lib/node_modules/npm/bin/npm-cli.js /usr/local/node24/bin/npm && \
    ln -s /usr/local/node24/lib/node_modules/npm/bin/npx-cli.js /usr/local/node24/bin/npx

RUN mkdir -p /usr/local/node26/bin
COPY --from=node26 /usr/local/bin/node /usr/local/node26/bin
COPY --from=node26 /usr/local/lib/node_modules /usr/local/node26/lib/node_modules
RUN  ln -s /usr/local/node26/lib/node_modules/npm/bin/npm-cli.js /usr/local/node26/bin/npm && \
    ln -s /usr/local/node26/lib/node_modules/npm/bin/npx-cli.js /usr/local/node26/bin/npx

RUN set -e; for version in 22 24 26; do \
    PATH="/usr/local/node${version}/bin:$PATH" \
    npm install -g --prefix "/usr/local/node${version}" vnu-jar; \
    done

# Install some packages that are useful within the images.
ARG DEBIAN_FRONTEND=noninteractive
ARG PACKAGES_JAVA="openjdk-17-jre-headless"
ARG PACKAGES_RUNTIME="bc curl git unzip jq ca-certificates default-mysql-client-core"
RUN apt-get update && apt-get install -y \
    $PACKAGES_RUNTIME $PACKAGES_JAVA \
    && rm -rf /var/lib/apt/lists/*

# Generate all the UTF-8 locales.
ADD root/tmp/setup/locales-gen.sh /tmp/setup/locales-gen.sh
RUN /tmp/setup/locales-gen.sh

# Setup the required extensions.
ADD root/tmp/setup/php-extensions.sh /tmp/setup/php-extensions.sh
RUN --mount=type=bind,from=ghcr.io/php/pie:1.5.5-bin,source=/pie,target=/usr/local/bin/pie \
    /tmp/setup/php-extensions.sh

# Install Microsoft sqlsrv.
ADD root/tmp/setup/sqlsrv-extension.sh /tmp/setup/sqlsrv-extension.sh
RUN --mount=type=bind,from=ghcr.io/php/pie:1.5.5-bin,source=/pie,target=/usr/local/bin/pie \
    /tmp/setup/sqlsrv-extension.sh

RUN mkdir /var/www/moodledata && chown www-data /var/www/moodledata && \
    mkdir /var/www/phpunitdata && chown www-data /var/www/phpunitdata && \
    mkdir /var/www/behatdata && chown www-data /var/www/behatdata && \
    mkdir /var/www/behatfaildumps && chown www-data /var/www/behatfaildumps && \
    mkdir /var/www/.npm && chown www-data /var/www/.npm && \
    mkdir /var/www/.nvm && chown www-data /var/www/.nvm

ADD root/usr /usr
ADD root/etc /etc
ADD root/system-docker-entrypoint.d/wwwroot.sh /system-docker-entrypoint.d/10-wwwroot.sh
ADD root/system-docker-entrypoint.d/nodeversion.sh /system-docker-entrypoint.d/20-nodeversion.sh

# Fix the original permissions of /tmp, the PHP default upload tmp dir.
RUN chmod 777 /tmp && chmod +t /tmp

# Allow configuration of the Apache DocumentRoot via environment variable.
# Note: Do not specify a default value here, as it will be set in the
#       `wwwroot.sh` script, which will be run before the Apache server starts.
#       This allows the user to override the default value by setting the
#       `APACHE_DOCUMENT_ROOT` environment variable when running the container.

RUN sed -ri -e 's!/var/www/html!${APACHE_DOCUMENT_ROOT}!g' /etc/apache2/sites-available/*.conf
RUN sed -ri -e 's!/var/www/!${APACHE_DOCUMENT_ROOT}!g' /etc/apache2/apache2.conf /etc/apache2/conf-available/*.conf

# Set the default Node.js version
ENV NODE_VERSION=22

# Copy composer from the official Composer image
COPY --from=composer:2 /usr/bin/composer /usr/local/bin/composer

# Add environment variables for PHP and Git commands used by our CI infrastructure
ENV phpcmd=php
ENV gitcmd=git

CMD ["apache2-foreground"]
ENTRYPOINT ["moodle-docker-php-entrypoint"]
