# The server image the person runs, with the dev tools that server/pyproject.toml pins, so each part of
# server-tests-split.sh starts at once.
FROM mythra-server
USER root
RUN (ldconfig -p | grep -q libatomic.so.1) || (apt-get update -qq && apt-get install -y -qq libatomic1)
COPY pyproject.toml /tmp/pyproject.toml
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('/tmp/pyproject.toml','rb'))['project']['optional-dependencies']['dev']))" | xargs pip install -q --disable-pip-version-check --no-warn-script-location
