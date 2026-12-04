# Fault-Matrix in Docker. The dashboard is inside the wheel (web/dist), so no Node here.
FROM python:3.13-slim AS build

WORKDIR /src
COPY pyproject.toml LICENSE NOTICE THIRD_PARTY_NOTICES.md ./
COPY src ./src
RUN pip wheel --no-deps --wheel-dir /wheels .

FROM python:3.13-slim

# No root at run time. 10001 keeps clear of host users in the mounted project folder.
RUN useradd --create-home --uid 10001 fault

COPY --from=build /wheels /tmp/wheels
RUN pip install --no-cache-dir /tmp/wheels/*.whl && rm -rf /tmp/wheels

# The project folder is the volume; results and serve.log are written inside it.
WORKDIR /work
RUN chown fault:fault /work

USER fault

ENTRYPOINT ["fault-matrix"]
# --host is the Docker-only option from the spec; a wildcard bind is refused without
# --allow-network, so the image passes it. Publish to the host with
# -p 127.0.0.1:8765:8765 so the dashboard never leaves the machine.
CMD ["serve", ".fault-matrix/results.json", "--host", "0.0.0.0", "--allow-network", "--no-browser"]
