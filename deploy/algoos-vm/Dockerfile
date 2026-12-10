# syntax=docker/dockerfile:1.7

# Build the native workers with GCC 16 (AlgoOS requires g++ 16+).
FROM gcc:16 AS native
RUN apt-get update && apt-get install -y --no-install-recommends \
      cmake ninja-build pkg-config libjson-c-dev libseccomp-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /src
COPY . .
RUN cmake -S nodes/workers/public/cpp -B build/cpp -G Ninja \
      -DCMAKE_BUILD_TYPE=RelWithDebInfo \
    && cmake --build build/cpp --parallel "$(nproc)"

# Install the Python runtime and the AlgoOS console script.
FROM gcc:16 AS python
ENV PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple \
    UV_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 python3-venv python3-pip ca-certificates \
    && rm -rf /var/lib/apt/lists/*
RUN python3 -m pip install --no-cache-dir --break-system-packages uv==0.13.9
WORKDIR /opt/algoos
COPY pyproject.toml uv.lock ./
COPY nodes ./nodes
COPY protocol ./protocol
COPY tests/support ./tests/support
COPY tests/fixtures ./tests/fixtures
RUN uv sync --frozen --no-dev --python /usr/bin/python3

FROM gcc:16 AS runtime
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3 libjson-c5 libseccomp2 ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && ln -sf /usr/local/bin/g++ /usr/bin/g++ \
    && ln -sf /usr/local/bin/gcc /usr/bin/gcc \
    && ln -sf /usr/local/bin/gcc /usr/bin/cc \
    && groupadd -g 10001 algoos \
    && useradd -u 10001 -g algoos -M -d /var/lib/algoos -s /usr/sbin/nologin algoos
WORKDIR /opt/algoos
COPY --from=python /opt/algoos /opt/algoos
COPY --from=native /src/build/cpp /opt/algoos/build/cpp
COPY deploy/algoos-vm/entrypoint.sh /usr/local/bin/algoos-entrypoint
RUN chmod 0755 /usr/local/bin/algoos-entrypoint \
    && install -d -o algoos -g algoos /run/algoos /var/lib/algoos /var/cache/algoos
ENV PATH=/opt/algoos/.venv/bin:$PATH \
    ALGOOS_POLICY=/opt/algoos/protocol/policy_v1.json \
    ALGOOS_MIGRATIONS_DIR=/opt/algoos/nodes/data/migrations \
    ALGOOS_PROBLEMS_DIR=/opt/algoos/tests/fixtures/problems \
    HOME=/tmp
USER algoos
ENTRYPOINT ["/usr/local/bin/algoos-entrypoint"]
CMD ["api"]
