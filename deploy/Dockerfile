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
# gcc:13 编译出的 planner_cli 需要 GLIBCXX_3.4.32，而 python:3.12-slim-bookworm
# 自带的 libstdc++ 较旧；把构建镜像里的运行库带到最终镜像，避免运行时报
# "version `GLIBCXX_3.4.32' not found"。
RUN mkdir -p /out/lib \
    && cp -L "$(g++ -print-file-name=libstdc++.so.6)" /out/lib/libstdc++.so.6 \
    && cp -L "$(g++ -print-file-name=libgcc_s.so.1)" /out/lib/libgcc_s.so.1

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
COPY --from=planner-build /out/lib /opt/gcc13-libs
COPY --from=planner-build /src/build/planner_cli /app/planner-cpp/build/planner_cli
COPY data/graph.campus-mm.json /app/data/graph.campus-mm.json
COPY data/map /app/data/map
COPY deploy /app/deploy

ENV PLANNER_GRAPH=/app/data/graph.campus-mm.json \
    HOST=0.0.0.0 \
    PORT=10000 \
    LD_LIBRARY_PATH=/opt/gcc13-libs

EXPOSE 10000

HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:' + __import__('os').environ.get('PORT', '10000') + '/health', timeout=8)"

CMD ["python", "-m", "deploy.agent_server"]
