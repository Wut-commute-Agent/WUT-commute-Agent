# syntax=docker/dockerfile:1
# Render 部署镜像：构建上下文必须是仓库根目录
#   docker build -f deploy/Dockerfile -t wut-commute-agent-api .

# ---------- 构建 C++ 规划器 ----------
FROM gcc:13-bookworm AS planner-build
WORKDIR /src
RUN apt-get update \
    && apt-get install -y --no-install-recommends cmake \
    && rm -rf /var/lib/apt/lists/*
COPY planner-cpp ./planner-cpp
COPY third_party ./third_party
RUN cmake -S planner-cpp -B build -DCMAKE_BUILD_TYPE=Release \
    && cmake --build build -j"$(nproc)"

# ---------- 运行时：Python agent + C++ planner ----------
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates libstdc++6 \
    && rm -rf /var/lib/apt/lists/*

COPY agent/requirements.txt /app/agent/requirements.txt
RUN pip install --no-cache-dir -r /app/agent/requirements.txt

COPY agent /app/agent
COPY tools/planner_reference.py /app/tools/planner_reference.py
COPY --from=planner-build /src/build/planner_cli /app/planner-cpp/build/planner_cli
COPY data/graph.campus-mm.json /app/data/graph.campus-mm.json
COPY data/map /app/data/map
COPY deploy /app/deploy

ENV PLANNER_GRAPH=/app/data/graph.campus-mm.json \
    HOST=0.0.0.0 \
    PORT=10000

EXPOSE 10000

HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:' + __import__('os').environ.get('PORT', '10000') + '/health', timeout=8)"

CMD ["python", "-m", "deploy.agent_server"]
