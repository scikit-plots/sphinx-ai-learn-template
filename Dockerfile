# Dockerfile — a reproducible build/preview container for the site.
#
#   docker build -t learn-site .
#   docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/site" learn-site   # strict HTML build
#   docker run --rm --user "$(id -u):$(id -g)" -p 8000:8000 -v "$PWD:/site" learn-site \
#       sphinx-autobuild docs docs/_build/live --host 0.0.0.0 --port 8000 \
#       --ignore "*/learn-ai/*.rst" --ignore "*/_build/*"
#
# Pin the base image by digest in production (`python:3.13-slim@sha256:...`).
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /site
COPY requirements/ /tmp/requirements/
RUN python -m pip install -r /tmp/requirements/dev.txt \
 && useradd --create-home --uid 1000 builder
USER builder

CMD ["python", "-m", "sphinx", "-b", "html", "-W", "--keep-going", "-j", "auto", "docs", "docs/_build/html"]
