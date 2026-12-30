package cn.edu.wut.commute;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.file.Files;
import java.nio.file.Path;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.context.ConfigurableApplicationContext;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
import static org.junit.jupiter.api.Assertions.*;

class PlannerLifecycleHttpTest {
    private static final JsonMapper JSON = JsonMapper.builder().build();
    private static final HttpClient HTTP = HttpClient.newHttpClient();
    @TempDir Path temporary;

    static HttpResponse<String> get(ConfigurableApplicationContext context, String path) throws Exception {
        return HTTP.send(HttpRequest.newBuilder(URI.create("http://localhost:"
                + context.getEnvironment().getProperty("local.server.port") + path)).GET().build(),
                HttpResponse.BodyHandlers.ofString());
    }

    @Test void invalidatedSnapshotHealthStays200AndNeverClaimsReadyWithoutPlanningCapability() throws Exception {
        Path graph = Files.copy(Path.of(RouteHttpTest.dependency("WUT_PLANNER_GRAPH")), temporary.resolve("graph.json"));
        try (var context = RouteHttpTest.startPersistent(RouteHttpTest.dependency("WUT_PLANNER_EXE"), graph.toString())) {
            RouteHttpTest.awaitReady(context);
            var before = JSON.readTree(get(context, "/api/v1/health").body());
            assertEquals("READY", before.path("state").stringValue());
            Path next = Files.copy(graph, temporary.resolve("next.json"));
            Files.move(next, graph, java.nio.file.StandardCopyOption.REPLACE_EXISTING);
            var response = get(context, "/api/v1/health");
            assertEquals(200, response.statusCode());
            var health = JSON.readTree(response.body());
            assertTrue(health.path("applicationLive").booleanValue());
            assertFalse(health.path("dataReady").booleanValue());
            assertFalse(health.path("plannerReady").booleanValue());
            assertTrue(health.path("graphVersion").isNull());
            assertNotEquals("READY", health.path("state").stringValue());
            assertEquals(503, RouteHttpTest.send(context, null).statusCode());
            assertQueryUnavailable(context, "规划服务或数据不可用");
        }
    }

    @Test void permanentlyInvalidProgramDoesNotClaimPreparationOrRecovery() throws Exception {
        Path program = temporary.resolve("invalid-planner");
        Files.writeString(program, "#!/no-such-interpreter\n");
        assertTrue(program.toFile().setExecutable(true));
        try (var context = RouteHttpTest.startPersistent(program.toString(), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
            RouteHttpTest.awaitStartupFailure(context);
            assertEquals("FAILED", JSON.readTree(get(context, "/api/v1/health").body()).path("state").asString());
            assertQueryUnavailable(context, "规划服务或数据不可用");
            assertEquals("规划服务或数据不可用", JSON.readTree(RouteHttpTest.send(context, null).body()).path("message").asString());
        }
    }

    @Test void asynchronousHandshakeGatesBothEntrypointsWhileDirectoryStaysAvailable() throws Exception {
        Path started = temporary.resolve("started");
        Path release = temporary.resolve("release");
        Path requests = temporary.resolve("requests");
        Path program = temporary.resolve("planner");
        Files.writeString(program, "#!/bin/sh\necho $$ > '" + started + "'\n"
                + "while [ ! -e '" + release + "' ]; do sleep 0.01; done\n"
                + "printf '%s\\n' '{\"ready\":true,\"schema_version\":\"0.2\",\"graph_version\":\"campus-mm-0.5\"}'\n"
                + "while IFS= read -r line; do echo request >> '" + requests + "'; done\n");
        assertTrue(program.toFile().setExecutable(true));
        long launch = System.nanoTime();
        try (var context = RouteHttpTest.start(program.toString(), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"), null, "persistent")) {
            long until = System.nanoTime() + java.util.concurrent.TimeUnit.SECONDS.toNanos(2);
            while (!Files.exists(started) && System.nanoTime() < until) Thread.sleep(5);
            assertTrue(Files.exists(started), "Application startup must asynchronously start the worker without a query");
            var health = JSON.readTree(get(context, "/api/v1/health").body());
            assertTrue(health.path("applicationLive").booleanValue());
            assertTrue(health.path("dataReady").booleanValue());
            assertFalse(health.path("plannerReady").booleanValue());
            assertEquals("STARTING", health.path("state").stringValue());
            assertTrue(health.path("handshakeMs").isNull());
            assertEquals(200, get(context, "/api/v1/places").statusCode());
            assertEquals(503, RouteHttpTest.send(context, null).statusCode());
            assertQueryUnavailable(context, "规划服务正在准备，请稍后重试");
            Files.createFile(release);
            do {
                health = JSON.readTree(get(context, "/api/v1/health").body());
                if (health.path("plannerReady").booleanValue()) break;
                Thread.sleep(5);
            } while (System.nanoTime() < until);
            assertEquals("READY", health.path("state").stringValue());
            assertTrue(health.path("plannerReady").booleanValue());
            assertTrue(health.path("handshakeMs").isIntegralNumber());
            assertTrue(health.path("handshakeMs").longValue() >= 0);
            assertTrue(health.path("handshakeMs").longValue() <= (System.nanoTime() - launch) / 1_000_000);
            assertFalse(Files.exists(requests), "Rejected queries and health must not touch planner stdin");
        }
    }

    private static void assertQueryUnavailable(ConfigurableApplicationContext context, String message) throws Exception {
        for (var response : java.util.List.of(
                RouteHttpTest.send(context, "{\"origin\":\"鉴湖主楼\",\"destination\":\"博学主楼\"}"),
                PlannerPersistentHttpTest.manualQuery(context,
                        "{\"originId\":\"jh_aite\",\"destinationId\":\"nh_bohu_zhu\",\"timeMode\":\"depart_now\"}"))) {
            assertEquals(503, response.statusCode());
            var body = JSON.readTree(response.body());
            assertEquals(java.util.Set.of("status", "code", "message", "requestId", "error"),
                    java.util.Set.copyOf(body.propertyNames()));
            assertEquals("ERROR", body.path("status").asString());
            assertEquals("PLANNER_UNAVAILABLE", body.path("code").asString());
            assertEquals(message, body.path("message").asString());
            assertTrue(body.path("requestId").isString());
            java.util.UUID.fromString(body.path("requestId").asString());
            assertEquals(body.path("requestId").asString(), response.headers().firstValue("X-Request-Id").orElseThrow());
            assertEquals(java.util.Set.of("code", "message"), java.util.Set.copyOf(body.path("error").propertyNames()));
            assertEquals(body.path("code"), body.at("/error/code"));
            assertEquals(body.path("message"), body.at("/error/message"));
        }
    }

    @Test void cliHealthAndLegacyReadinessOnlyInspectPreconditionsWithoutExecutingAQuery() throws Exception {
        Path requests = temporary.resolve("requests");
        Path program = temporary.resolve("planner");
        Files.writeString(program, "#!/bin/sh\necho invoked >> '" + requests + "'\nexit 1\n");
        assertTrue(program.toFile().setExecutable(true));
        try (var context = RouteHttpTest.start(program.toString(), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
            for (int i = 0; i < 12; i++) {
                var response = get(context, "/api/v1/health");
                assertEquals(200, response.statusCode());
                JsonNode health = JSON.readTree(response.body());
                assertEquals(7, health.size());
                assertTrue(health.path("applicationLive").booleanValue());
                assertTrue(health.path("dataReady").booleanValue());
                assertTrue(health.path("plannerReady").booleanValue());
                assertEquals("cli", health.path("mode").stringValue());
                assertEquals("READY", health.path("state").stringValue());
                assertEquals("campus-mm-0.5", health.path("graphVersion").stringValue());
                assertTrue(health.path("handshakeMs").isNull(), "CLI cannot pretend to have handshaken");
                var legacy = RouteHttpTest.send(context, null);
                assertEquals(200, legacy.statusCode());
                assertEquals(3, JSON.readTree(legacy.body()).size());
            }
            assertFalse(Files.exists(requests), "Neither check can invoke the planner or consume quota");
        }
    }
}
