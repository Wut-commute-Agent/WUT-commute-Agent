# syntax=docker/dockerfile:1
FROM maven:3.9-eclipse-temurin-21 AS java-build
WORKDIR /build
COPY backend/pom.xml ./
COPY backend/src/main/ src/main/
RUN --mount=type=cache,target=/root/.m2/repository mvn -B -ntp -Dmaven.test.skip=true package

FROM ubuntu:24.04 AS planner-build
RUN apt-get update && apt-get install -y --no-install-recommends cmake g++ make \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /build
COPY third_party/nlohmann/ third_party/nlohmann/
COPY planner-cpp/CMakeLists.txt planner-cpp/
COPY planner-cpp/src/ planner-cpp/src/
RUN cmake -S planner-cpp -B out -DCMAKE_BUILD_TYPE=Release && cmake --build out -j 2

FROM eclipse-temurin:21-jre-noble
WORKDIR /app
COPY --from=java-build /build/target/*.jar app.jar
COPY --from=planner-build /build/out/planner_cli planner_cli
COPY data/graph.campus-mm.json graph.json
ENV WUT_PLANNER_EXE=/app/planner_cli WUT_PLANNER_GRAPH=/app/graph.json
USER 10001:10001
RUN test -x /usr/bin/setsid && command -v curl && ./planner_cli --serve graph.json </dev/null
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=3s --start-period=20s --retries=3 \
    CMD ["curl", "-fsS", "--max-time", "2", "http://127.0.0.1:8080/api/route-queries/readiness"]
ENTRYPOINT ["java", "-Xmx1024m", "-jar", "/app/app.jar"]
