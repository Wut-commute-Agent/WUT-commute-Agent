# 构建上下文必须是仓库根目录（需要 third_party 和 data）：
#   docker build -f planner-cpp/Dockerfile -t wut-planner .
#   echo '{"origin":{"node_id":"jh_aite"},"destination":{"node_id":"nh_bohu_zhu"},"time":{"mode":"arrive_by","value":"2026-12-20T08:00:00+08:00"}}' | docker run -i --rm wut-planner
#   （图数据是三校区图 data/graph.campus-mm.json；契约见 contract/v0.2/）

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
ENTRYPOINT ["/app/planner_cli", "/app/data/graph.campus-mm.json"]
