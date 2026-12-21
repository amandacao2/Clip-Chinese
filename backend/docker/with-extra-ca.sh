#!/bin/sh
# Run a build command trusting an extra CA (BuildKit secret `extra_ca`), for builds behind
# a TLS-intercepting proxy. Without the secret this is a plain exec.
set -e
if [ -s /run/secrets/extra_ca ]; then
  cat /etc/ssl/certs/ca-certificates.crt /run/secrets/extra_ca > /tmp/build-ca.pem
  export SSL_CERT_FILE=/tmp/build-ca.pem
fi
exec "$@"
