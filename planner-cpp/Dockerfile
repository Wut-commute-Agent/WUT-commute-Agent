# 构建上下文必须是仓库根目录（需要 third_party 和 data）：
#   docker build -f planner-cpp/Dockerfile -t wut-planner .
#   echo '{"origin":{"node_id":"nh_canteen_e"},"destination":{"node_id":"mfs_west_teach"},"time":{"mode":"depart_now"}}' | docker run -i --rm wut-planner

FROM gcc:13 AS build
WORKDIR /src
RUN apt-get update && apt-get install -y --no-install-recommends cmake \
    && rm -rf /var/lib/apt/lists/*
COPY planner-cpp ./planner-cpp
COPY third_party ./third_party
RUN cmake -S planner-cpp -B build -DCMAKE_BUILD_TYPE=Release \
 && cmake --build build -j"$(nproc)"

FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends libstdc++6 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY --from=build /src/build/planner_cli /app/planner_cli
COPY data /app/data
ENTRYPOINT ["/app/planner_cli", "/app/data/graph.sample.json"]
