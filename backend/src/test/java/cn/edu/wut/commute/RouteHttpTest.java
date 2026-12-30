package cn.edu.wut.commute;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.OffsetDateTime;
import java.util.Map;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.SpringApplication;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.core.env.MapPropertySource;
import tools.jackson.databind.json.JsonMapper;

import static org.junit.jupiter.api.Assertions.*;

class RouteHttpTest {
    private static final JsonMapper JSON = JsonMapper.builder().build();
    private static final HttpClient HTTP = HttpClient.newHttpClient();
    private static final String QUERY = "{\"origin\":\"鉴湖主楼\",\"destination\":\"博学主楼\"}";
    @TempDir Path temporary;

    static String dependency(String name) {
        String value = System.getenv(name);
        assertNotNull(value, "真实验收必须配置 " + name);
        assertFalse(value.isBlank(), "真实验收必须配置 " + name);
        assertTrue(Files.isRegularFile(Path.of(value)), "真实验收缺少 " + name);
        return value;
    }

    static ConfigurableApplicationContext start(String exe, String graph) {
        return start(exe, graph, null, "cli");
    }

    static ConfigurableApplicationContext start(String exe, String graph, java.time.Clock clock) {
        return start(exe, graph, clock, "cli");
    }

    static ConfigurableApplicationContext startPersistent(String exe, String graph) {
        return start(exe, graph, null, "persistent");
    }

    static ConfigurableApplicationContext start(String exe, String graph, java.time.Clock clock, String mode) {
        SpringApplication app = new SpringApplication(CommuteBrainApplication.class);
        app.addInitializers(ctx -> ctx.getEnvironment().getPropertySources().addFirst(
                new MapPropertySource("test", Map.of("server.port", "0", "wut.planner.exe", exe,
                        "wut.planner.graph", graph, "wut.planner.mode", mode, "spring.main.banner-mode", "off"))));
        if (clock != null) {
            app.addInitializers(ctx -> ctx.getBeanFactory().registerSingleton("clock", clock));
        }
        return app.run();
    }

    static void awaitReady(ConfigurableApplicationContext context) throws Exception {
        long deadline = System.nanoTime() + java.util.concurrent.TimeUnit.SECONDS.toNanos(12);
        boolean ready = false;
        do {
            var request = HttpRequest.newBuilder(URI.create("http://localhost:"
                    + context.getEnvironment().getProperty("local.server.port") + "/api/v1/health")).GET().build();
            var response = HTTP.send(request, HttpResponse.BodyHandlers.ofString());
            assertEquals(200, response.statusCode());
            ready = JSON.readTree(response.body()).path("plannerReady").asBoolean();
            if (ready) break;
            Thread.sleep(25);
        } while (System.nanoTime() < deadline);
        assertTrue(ready, "Planner must become ready within 12 seconds");
    }

    static void awaitStartupFailure(ConfigurableApplicationContext context) throws Exception {
        long deadline = System.nanoTime() + java.util.concurrent.TimeUnit.SECONDS.toNanos(12);
        String state;
        do {
            var request = HttpRequest.newBuilder(URI.create("http://localhost:"
                    + context.getEnvironment().getProperty("local.server.port") + "/api/v1/health")).GET().build();
            var response = HTTP.send(request, HttpResponse.BodyHandlers.ofString());
            assertEquals(200, response.statusCode());
            state = JSON.readTree(response.body()).path("state").asString();
            if (java.util.Set.of("FAILED", "RECOVERING").contains(state)) break;
            Thread.sleep(25);
        } while (System.nanoTime() < deadline);
        assertTrue(java.util.Set.of("FAILED", "RECOVERING").contains(state), "Expected initial startup failure after cleanup, got " + state);
    }

    static HttpResponse<String> send(ConfigurableApplicationContext context, String body) throws Exception {
        String base = "http://localhost:" + context.getEnvironment().getProperty("local.server.port") + "/api/route-queries";
        var builder = HttpRequest.newBuilder(URI.create(base + (body == null ? "/readiness" : "")));
        if (body == null) builder.GET();
        else builder.header("Content-Type", "application/json").POST(HttpRequest.BodyPublishers.ofString(body));
        return HTTP.send(builder.build(), HttpResponse.BodyHandlers.ofString());
    }

    @Test
    void realPlannerSupportsBothDirections() throws Exception {
        try (var context = start(dependency("WUT_PLANNER_EXE"), dependency("WUT_PLANNER_GRAPH"))) {
            assertEquals(200, send(context, null).statusCode());
            for (String[] places : new String[][] {{"鉴湖主楼", "博学主楼", "爱特楼", "博学主楼"},
                    {"博学主楼", "鉴湖主楼", "博学主楼", "爱特楼"}}) {
                var response = send(context, "{\"origin\":\"" + places[0] + "\",\"destination\":\"" + places[1] + "\"}");
                assertEquals(200, response.statusCode());
                assertEquals("cpp", response.headers().firstValue("X-Planner-Backend").orElse(""));
                assertEquals("campus-mm-0.5", response.headers().firstValue("X-Graph-Version").orElse(""));
                var json = JSON.readTree(response.body());
                assertFalse(json.path("mock").asBoolean());
                assertEquals("OK", json.path("status").asString());
                assertEquals(places[2], json.at("/legs/0/from").asString());
                var legs = json.path("legs");
                assertEquals(places[3], legs.get(legs.size() - 1).path("to").asString());
                assertTrue(json.path("durationMinutes").asInt() > 0);
                OffsetDateTime.parse(json.path("arriveAt").asString());
                assertFalse(response.body().contains(System.getProperty("user.home")));
            }
        }
    }

    private Path responder(String response) throws Exception {
        Path file = Files.createTempFile(temporary, "planner-", ".sh");
        Files.writeString(file, "#!/bin/sh\ncat >/dev/null\ncat <<'RESULT'\n" + response + "\nRESULT\n");
        assertTrue(file.toFile().setExecutable(true));
        return file;
    }

    static String fixture() {
        return """
                {"schema_version":"0.2","status":"OK",
                 "data_freshness":{"graph_version":"campus-mm-0.5"},"best_journey_id":"recommended",
                 "journeys":[
                  {"journey_id":"alternative","summary":{"total_minutes":22,"depart_at":"2026-12-27T08:00:00+08:00","arrive_at":"2026-12-27T08:22:00+08:00"},
                   "legs":[{"mode":"walk","start_at":"2026-12-27T08:00:00+08:00","end_at":"2026-12-27T08:22:00+08:00","minutes":22,"from":{"name":"爱特楼","node_id":"jh_aite"},"to":{"name":"博学主楼","node_id":"nh_bohu_zhu"}}]},
                  {"journey_id":"recommended","summary":{"total_minutes":19,"depart_at":"2026-12-27T08:00:00+08:00","arrive_at":"2026-12-27T08:19:00+08:00"},
                   "legs":[{"mode":"walk","start_at":"2026-12-27T08:00:00+08:00","end_at":"2026-12-27T08:19:00+08:00","minutes":19,"from":{"name":"爱特楼","node_id":"jh_aite"},"to":{"name":"博学主楼","node_id":"nh_bohu_zhu"}}]}]}
                """;
    }

    @Test
    void recommendationUsesBestJourneyIdRatherThanArrayPosition() throws Exception {
        try (var context = start(responder(fixture()).toString(), dependency("WUT_PLANNER_GRAPH"))) {
            var response = send(context, QUERY);
            assertEquals(200, response.statusCode());
            assertEquals(19, JSON.readTree(response.body()).path("durationMinutes").asInt());
        }
    }

    @Test
    void compactCandidatesMayCarryOnlyAnOptionalTitle() throws Exception {
        String titled = fixture().replace("\"summary\":", "\"title\":\"步行路线\",\"summary\":");
        try (var context = start(responder(titled).toString(), dependency("WUT_PLANNER_GRAPH"))) {
            var response = send(context, QUERY);
            assertEquals(200, response.statusCode());
            assertEquals(19, JSON.readTree(response.body()).path("durationMinutes").asInt());
        }
    }

    @Test
    void compactProtocolIsEquallyUsableByBothEntrancesWithoutInventingDetails() throws Exception {
        String compact = fixture().replace("\"summary\":", "\"extension\":{\"future\":true},\"summary\":")
                .replace("\"total_minutes\":19", "\"cost_cny\":null,\"total_minutes\":19");
        try (var context = start(responder(compact).toString(), dependency("WUT_PLANNER_GRAPH"))) {
            var legacy = send(context, QUERY);
            var manual = PlannerPersistentHttpTest.manualQuery(context,
                    "{\"originId\":\"jh_aite\",\"destinationId\":\"nh_bohu_zhu\",\"timeMode\":\"depart_now\",\"timeValue\":null}");
            assertEquals(200, legacy.statusCode());
            assertEquals(200, manual.statusCode());
            var current = JSON.readTree(manual.body());
            assertEquals("recommended", current.path("best_journey_id").stringValue());
            assertEquals("alternative", current.at("/journeys/0/journey_id").stringValue());
            assertEquals(19, current.at("/journeys/1/summary/total_minutes").intValue());
            assertTrue(current.at("/journeys/1/summary/cost_cny").isNull());
            for (String key : new String[]{"title", "on_time", "score", "path", "weather_adjustment"}) {
                assertTrue(current.at("/journeys/1/" + key).isNull(), key + " must stay unknown");
            }
            assertTrue(current.at("/journeys/1/legs/0/geometry").isEmpty());
            assertFalse(manual.body().contains("extension"));
            assertTrue(JSON.readTree(legacy.body()).path("costCny").isNull());
        }
    }

    @Test
    void invalidAlternativeCannotHideBehindValidRecommendation() throws Exception {
        String response = fixture().replace("\"minutes\":22", "\"minutes\":-1");
        try (var context = start(responder(response).toString(), dependency("WUT_PLANNER_GRAPH"))) {
            assertEquals(502, send(context, QUERY).statusCode());
        }
    }

    @Test
    void incompatibleProtocolAndGraphAreRejected() throws Exception {
        for (String[] failure : new String[][] {
                {fixture().replace("\"schema_version\":\"0.2\"", "\"schema_version\":\"0.1\""), "502"},
                {fixture().replace("campus-mm-0.5", "other-graph"), "503"},
                {fixture().replace("\"best_journey_id\":\"recommended\"", "\"best_journey_id\":\"absent\""), "502"},
                {"", "502"}, {"not-json", "502"},
                {fixture().replace("\"status\":\"OK\"", "\"status\":\"ERROR\""), "502"}}) {
            try (var context = start(responder(failure[0]).toString(), dependency("WUT_PLANNER_GRAPH"))) {
                assertEquals(Integer.parseInt(failure[1]), send(context, QUERY).statusCode());
                new cn.edu.wut.commute.planner.execution.PlannerEventBridge(context).await(0, "RELEASED", 1, 3);
                // After confirmed cleanup CLI checks only preconditions; bad protocol still fails the actual query above.
                assertEquals(200, send(context, null).statusCode());
                assertTrue(JSON.readTree(PlannerLifecycleHttpTest.get(context, "/api/v1/health").body()).path("handshakeMs").isNull());
            }
        }
    }

    @Test
    void unrelatedRouteAndInvalidNoRouteStatusCannotBecomeSuccess() throws Exception {
        for (String response : new String[] {
                fixture().replace("\"node_id\":\"jh_aite\"", "\"node_id\":\"wrong-node\""),
                fixture().replace("\"status\":\"OK\"", "\"status\":\"NO_ROUTE\",\"error\":{\"code\":\"NO_EDGE\"}"),
                fixture().replace("\"schema_version\":\"0.2\"", "\"schema_version\":0.2"),
                "{\"schema_version\":\"0.2\",\"data_freshness\":{\"graph_version\":\"campus-mm-0.5\"},\"status\":\"NO_ROUTE\",\"error\":{\"code\":\"INTERNAL_ERROR\"}}"}) {
            try (var context = start(responder(response).toString(), dependency("WUT_PLANNER_GRAPH"))) {
                assertEquals(502, send(context, QUERY).statusCode());
            }
        }
    }

    @Test
    void invalidInputIsRejectedEvenWhenPlannerIsUnavailable() throws Exception {
        try (var context = start("", "")) {
            for (String body : new String[] {"{}", "null", "{", "{\"origin\":\"\",\"destination\":\"博学主楼\"}",
                    "{\"origin\":\"鉴湖主楼\"}", "{\"origin\":\"鉴湖主楼\",\"destination\":\"鉴湖主楼\"}",
                    "{\"origin\":\"unknown\",\"destination\":\"博学主楼\"}"}) {
                assertEquals(400, send(context, body).statusCode());
            }
        }
    }

    @Test
    void invalidGraphOrUnstartableProgramIsUnavailable() throws Exception {
        Path broken = temporary.resolve("broken-program");
        Files.writeString(broken, "#!/no-such-interpreter\n");
        assertTrue(broken.toFile().setExecutable(true));
        Path graph = temporary.resolve("graph.json");
        Files.writeString(graph, "not a graph");
        Path incompatible = temporary.resolve("other-graph.json");
        Files.writeString(incompatible, Files.readString(Path.of(dependency("WUT_PLANNER_GRAPH")))
                .replace("campus-mm-0.5", "other-version"));
        Path missingNode = temporary.resolve("missing-node.json");
        Files.writeString(missingNode, Files.readString(Path.of(dependency("WUT_PLANNER_GRAPH")))
                .replace("jh_aite", "removed-node"));
        for (String[] config : new String[][] {
                {broken.toString(), dependency("WUT_PLANNER_GRAPH")},
                {dependency("WUT_PLANNER_EXE"), graph.toString()},
                {dependency("WUT_PLANNER_EXE"), incompatible.toString()},
                {dependency("WUT_PLANNER_EXE"), missingNode.toString()}}) {
            try (var context = start(config[0], config[1])) {
                // Version strings are snapshot metadata, not a Java whitelist. Missing legacy
                // targets reject that old query only; a location-independent readiness check stays ready.
                boolean changedVersion = config[1].equals(incompatible.toString());
                boolean removedLegacy = config[1].equals(missingNode.toString());
                assertEquals(changedVersion ? 200 : removedLegacy ? 400 : 503, send(context, QUERY).statusCode());
                assertEquals(changedVersion || removedLegacy ? 200 : 503, send(context, null).statusCode());
            }
        }
    }

    @Test
    void incompleteAndMissingDependenciesAreNotReadyAndNeverSimulated() throws Exception {
        String exe = dependency("WUT_PLANNER_EXE");
        String graph = dependency("WUT_PLANNER_GRAPH");
        for (String[] config : new String[][] {{"", ""}, {exe, ""}, {"", graph},
                {"/does-not-exist", graph}, {exe, "/does-not-exist"}}) {
            try (var context = start(config[0], config[1])) {
                assertEquals(503, send(context, null).statusCode());
                var response = send(context, QUERY);
                assertEquals(503, response.statusCode());
                assertFalse(response.body().contains("\"mock\":true"));
            }
        }
    }
}
