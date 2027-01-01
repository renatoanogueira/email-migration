FROM debian:bookworm-slim

ARG IMAPSYNC_VERSION=2.314
ARG IMAPSYNC_SHA256=89faed96f7c389723ddd7e78a00421b90d5b85bf79407fcf1b11209f3d4d7416

RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl procps python3 \
      libauthen-ntlm-perl libcgi-pm-perl libcrypt-openssl-rsa-perl libdata-uniqid-perl libdigest-hmac-perl \
      libencode-imaputf7-perl libfile-copy-recursive-perl libfile-tail-perl libio-socket-inet6-perl \
      libio-socket-ssl-perl libio-tee-perl libjson-webtoken-perl libmail-imapclient-perl libreadonly-perl \
      libregexp-common-perl libsys-meminfo-perl libterm-readkey-perl libunicode-string-perl liburi-perl libwww-perl \
 && curl -fsSL -o /usr/local/bin/imapsync \
      "https://raw.githubusercontent.com/imapsync/imapsync/imapsync-${IMAPSYNC_VERSION}/imapsync" \
 && echo "${IMAPSYNC_SHA256}  /usr/local/bin/imapsync" | sha256sum -c - \
 && chmod 0755 /usr/local/bin/imapsync \
 && apt-get purge -y --auto-remove curl \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 10001 migrator

COPY email_migration /opt/app/email_migration
ENV PYTHONPATH=/opt/app PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

USER migrator
WORKDIR /data
ENTRYPOINT ["python3", "-m", "email_migration"]
CMD ["--help"]
