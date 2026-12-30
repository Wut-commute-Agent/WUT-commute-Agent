package cn.edu.wut.commute;

import java.net.URI;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.ArrayList;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.context.ConfigurableApplicationContext;
import tools.jackson.databind.json.JsonMapper;

import static org.junit.jupiter.api.Assertions.*;

/** Resident C++ worker (--serve) path: real planner behaviour plus fault isolation and recovery. */
class PlannerPersistentHttpTest {
    private static final JsonMapper JSON = JsonMapper.builder().build();
    private static final String QUERY = "{\"origin\":\"鉴湖主楼\",\"destination\":\"博学主楼\"}";
    private static final String READY =
            "{\"ready\":true,\"schema_version\":\"0.2\",\"graph_version\":\"campus-mm-0.5\"}";
    @TempDir Path temporary;

    static HttpResponse<String> manualQuery(ConfigurableApplicationContext context, String body) throws Exception {
        var builder = HttpRequest.newBuilder(URI.create("http://localhost:"
                + context.getEnvironment().getProperty("local.server.port") + "/api/v1/route-queries"));
        builder.header("Content-Type", "application/json").POST(HttpRequest.BodyPublishers.ofString(body));
        return java.net.http.HttpClient.newHttpClient().send(builder.build(), HttpResponse.BodyHandlers.ofString());
    }

    private static String compactFixture() throws Exception {
        return JSON.writeValueAsString(JSON.readTree(RouteHttpTest.fixture()));
    }

    private Path serveFake(String script) throws Exception {
        Path file = Files.createTempFile(temporary, "serve-planner-", ".sh");
        Files.writeString(file, "#!/bin/sh\n" + script + "\n");
        assertTrue(file.toFile().setExecutable(true));
        return file;
    }

    private static String compactFixtureWithNewline() throws Exception {
        return compactFixture() + "\n";
    }

    @Test
    void realPersistentWorkerServesBothDirectionsArriveByAndDeadlineInfeasible() throws Exception {
        try (var context = RouteHttpTest.startPersistent(RouteHttpTest.dependency("WUT_PLANNER_EXE"),
                RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
            RouteHttpTest.awaitReady(context);
            assertEquals(200, RouteHttpTest.send(context, null).statusCode());
            for (String[] places : new String[][] {{"鉴湖主楼", "博学主楼", "爱特楼", "博学主楼"},
                    {"博学主楼", "鉴湖主楼", "博学主楼", "爱特楼"}}) {
                var response = RouteHttpTest.send(context,
                        "{\"origin\":\"" + places[0] + "\",\"destination\":\"" + places[1] + "\"}");
                assertEquals(200, response.statusCode());
                assertEquals("cpp", response.headers().firstValue("X-Planner-Backend").orElse(""));
                var json = JSON.readTree(response.body());
                assertEquals("OK", json.path("status").asString());
                assertEquals(places[2], json.at("/legs/0/from").asString());
                var legs = json.path("legs");
                assertEquals(places[3], legs.get(legs.size() - 1).path("to").asString());
            }
            var deadline = OffsetDateTime.now(ZoneOffset.ofHours(8)).plusDays(1).withHour(8).withMinute(0)
                    .withSecond(0).withNano(0);
            var arrive = manualQuery(context, "{\"originId\":\"jh_aite\",\"destinationId\":\"nh_bohu_zhu\","
                    + "\"timeMode\":\"arrive_by\",\"timeValue\":\"" + deadline + "\"}");
            assertEquals(200, arrive.statusCode());
            assertEquals("OK", JSON.readTree(arrive.body()).path("status").asString());

            var missed = manualQuery(context, "{\"originId\":\"jh_aite\",\"destinationId\":\"nh_bohu_zhu\","
                    + "\"timeMode\":\"arrive_by\",\"timeValue\":\""
                    + OffsetDateTime.now(ZoneOffset.ofHours(8)).plusMinutes(2) + "\"}");
            assertEquals(200, missed.statusCode());
            var missedJson = JSON.readTree(missed.body());
            assertEquals("NO_ROUTE", missedJson.path("status").asString());
            assertEquals("DEADLINE_INFEASIBLE", missedJson.at("/error/code").asString());
            assertFalse(missedJson.path("fastest_partial").isMissingNode()
                    || missedJson.path("fastest_partial").isNull());
        }
    }

    @Test
    void realPersistentWorkerReturnsNoEdgeOnIsolatedGraph() throws Exception {
        var graph = JSON.readTree(Files.readAllBytes(Path.of(RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))));
        var isolated = JSON.createObjectNode();
        for (String key : graph.propertyNames()) isolated.set(key, graph.path(key));
        for (String key : new String[] {"walk_edges", "bus_rides"}) {
            var retained = JSON.createArrayNode();
            for (var edge : graph.path(key)) {
                if (!"jh_aite".equals(edge.path("from").asString()) && !"jh_aite".equals(edge.path("to").asString())) {
                    retained.add(edge);
                }
            }
            isolated.set(key, retained);
        }
        var file = temporary.resolve("isolated.json");
        Files.write(file, JSON.writeValueAsBytes(isolated));
        try (var context = RouteHttpTest.startPersistent(RouteHttpTest.dependency("WUT_PLANNER_EXE"), file.toString())) {
            RouteHttpTest.awaitReady(context);
            var response = manualQuery(context, "{\"originId\":\"jh_aite\",\"destinationId\":\"jh_xuehai\","
                    + "\"timeMode\":\"depart_now\",\"timeValue\":null}");
            assertEquals(200, response.statusCode());
            var json = JSON.readTree(response.body());
            assertEquals("NO_ROUTE", json.path("status").asString());
            assertEquals("NO_EDGE", json.at("/error/code").asString());
        }
    }

    @org.junit.jupiter.params.ParameterizedTest
    @org.junit.jupiter.params.provider.ValueSource(strings = {"WUT_PLANNER_GRAPH", "WUT_PLANNER_GRAPH_06"})
    void persistentCrashRecoversWithoutReplayAndAnExplicitRetryUsesRealCpp(String graphKey) throws Exception {
        String version = graphKey.endsWith("06") ? "campus-mm-0.6" : "campus-mm-0.5";
        Path sent = temporary.resolve("sent");
        Path fake = serveFake("printf '%s\\n' '" + READY.replace("campus-mm-0.5", version)
                + "'\nread -r line\necho sent >> '" + sent + "'\nexit 1\n");
        Path realExe = Path.of(RouteHttpTest.dependency("WUT_PLANNER_EXE"));
        try (var context = RouteHttpTest.startPersistent(fake.toString(), RouteHttpTest.dependency(graphKey))) {
            RouteHttpTest.awaitReady(context);
            var events = new cn.edu.wut.commute.planner.execution.PlannerEventBridge(context);
            assertEquals(502, RouteHttpTest.send(context, QUERY).statusCode());
            var failed = events.await(0, "RELEASED", 1, 3);
            assertEquals(0, failed.get(0).occupied());
            // Atomic replacement avoids presenting a partially copied executable to recovery.
            Path restored = Files.copy(realExe, temporary.resolve("restored"));
            assertTrue(restored.toFile().setExecutable(true));
            Files.move(restored, fake, java.nio.file.StandardCopyOption.REPLACE_EXISTING);
            RouteHttpTest.awaitReady(context); // No planning request drives startup/recovery.
            assertEquals(1, Files.readAllLines(sent).size());
            assertEquals(1, events.after(0).stream().filter(e -> e.action().equals("ADMITTED")).count());
            assertEquals(1, events.after(0).stream().filter(e -> e.action().equals("FINISHED")).count());
            var retried = RouteHttpTest.send(context, QUERY);
            assertEquals(200, retried.statusCode());
            assertEquals("cpp", retried.headers().firstValue("X-Planner-Backend").orElseThrow());
            assertEquals(version, retried.headers().firstValue("X-Graph-Version").orElseThrow());
            var result = JSON.readTree(retried.body());
            assertEquals("OK", result.path("status").asString());
            assertFalse(result.path("mock").asBoolean(true));
            assertTrue(result.path("durationMinutes").asInt() > 0);
            assertFalse(result.path("legs").isEmpty());
            assertEquals(0, events.await(0, "RELEASED", 2, 3).get(1).occupied());
            System.out.printf("recovery-real-cpp graph=%s status=200 explicit_retry=true%n", version);
        }
    }

    @Test
    void contradictoryFastestReferenceRejectsAndReplacesTheResidentWorker() throws Exception {
        var valid = (tools.jackson.databind.node.ObjectNode) JSON.readTree(compactFixture());
        var candidate = valid.path("journeys").get(0);
        var noEdge = JSON.createObjectNode().put("schema_version", "0.2").put("status", "NO_ROUTE");
        noEdge.putObject("error").put("code", "NO_EDGE");
        noEdge.set("fastest_partial", candidate);
        assertResidentResponseRejectedAndWorkerReplaced(JSON.writeValueAsString(noEdge), compactFixture());
        valid.set("fastest_partial", candidate);
        assertResidentResponseRejectedAndWorkerReplaced(JSON.writeValueAsString(valid), compactFixture());
    }

    @Test
    void missingDetailedScoreIsRejectedBeforeResidentWorkerCanBeReused() throws Exception {
        var real = new TestPlanner(Path.of(RouteHttpTest.dependency("WUT_PLANNER_EXE")),
                Path.of(RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))).departNow("jh_aite", "nh_bohu_zhu");
        var broken = (tools.jackson.databind.node.ObjectNode) JSON.readTree(JSON.writeValueAsBytes(real));
        for (var journey : broken.path("journeys")) {
            assertTrue(journey.at("/score/total").isNumber(), "Control must be a complete detailed candidate");
            ((tools.jackson.databind.node.ObjectNode) journey.path("score")).remove("total");
        }
        assertResidentResponseRejectedAndWorkerReplaced(JSON.writeValueAsString(broken), JSON.writeValueAsString(real));
    }

    private void assertResidentResponseRejectedAndWorkerReplaced(String broken, String valid) throws Exception {
        Path marker = Files.createTempFile(temporary, "worker-pids-", ".txt");
        Path response = Files.createTempFile(temporary, "response-", ".json");
        Files.writeString(response, broken + "\n");
        Path fake = serveFake("echo $$ >> '" + marker + "'\n"
                + "printf '%s\\n' '" + READY + "'\n"
                + "while IFS= read -r line; do cat '" + response + "'; done\n");
        try (var context = RouteHttpTest.startPersistent(fake.toString(), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
            RouteHttpTest.awaitReady(context);
            var rejected = RouteHttpTest.send(context, QUERY);
            assertEquals(502, rejected.statusCode());
            assertTrue(rejected.body().contains("PLANNER_INVALID_RESPONSE"));
            Files.writeString(response, valid + "\n");
            RouteHttpTest.awaitReady(context);
            assertEquals(200, RouteHttpTest.send(context, QUERY).statusCode());
            var pids = Files.readAllLines(marker);
            assertEquals(2, pids.size(), "Rejected response must quarantine the resident worker before the next request");
            assertNotEquals(pids.get(0), pids.get(1));
        }
    }

    @Test
    void persistentHangTimesOutAndRecoveryUsesRealPlanner() throws Exception {
        Path realExe = Path.of(RouteHttpTest.dependency("WUT_PLANNER_EXE"));
        Path fake = serveFake("printf '%s\\n' '" + READY + "'\nexec sleep 30\n");
        try (var context = RouteHttpTest.startPersistent(fake.toString(), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
            RouteHttpTest.awaitReady(context);
            long start = System.nanoTime();
            assertEquals(504, RouteHttpTest.send(context, QUERY).statusCode());
            assertTrue((System.nanoTime() - start) / 1_000_000 >= 4900, "挂起应等待完整 5 秒预算后超时");
            Files.copy(realExe, fake, java.nio.file.StandardCopyOption.REPLACE_EXISTING);
            assertTrue(fake.toFile().setExecutable(true));
            RouteHttpTest.awaitReady(context);
            assertEquals(200, RouteHttpTest.send(context, QUERY).statusCode());
        }
    }

    @Test
    void persistentExcessOutputAndBadJsonAre502() throws Exception {
        Path excess = serveFake("printf '%s\\n' '" + READY + "'\nread -r line\n"
                + "head -c 2097152 /dev/zero | tr '\\0' a\n");
        try (var context = RouteHttpTest.startPersistent(excess.toString(), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
            RouteHttpTest.awaitReady(context);
            long start = System.nanoTime();
            assertEquals(502, RouteHttpTest.send(context, QUERY).statusCode());
            assertTrue((System.nanoTime() - start) / 1_000_000 < 4500, "超量输出不应等待超时");
        }
        Path bad = serveFake("printf '%s\\n' '" + READY + "'\n"
                + "while IFS= read -r line; do printf '%s\\n' 'not-json'; done\n");
        try (var context = RouteHttpTest.startPersistent(bad.toString(), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
            RouteHttpTest.awaitReady(context);
            assertEquals(502, RouteHttpTest.send(context, QUERY).statusCode());
        }
    }

    @Test
    void persistentStartupFailureIs503AndRecovers() throws Exception {
        Path badGraph = temporary.resolve("bad-graph.json");
        Files.writeString(badGraph, "not a graph");
        try (var context = RouteHttpTest.startPersistent(RouteHttpTest.dependency("WUT_PLANNER_EXE"), badGraph.toString())) {
            assertEquals(503, RouteHttpTest.send(context, null).statusCode());
            assertEquals(503, RouteHttpTest.send(context, QUERY).statusCode());
        }
        // A program without --serve support cannot become a resident worker either. Repeated
        // startup failures must release each permit instead of leaking all ten slots.
        Path legacy = serveFake("exit 3\n");
        try (var context = RouteHttpTest.startPersistent(legacy.toString(), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
            for (int attempt = 0; attempt < 12; attempt++) {
                var response = RouteHttpTest.send(context, QUERY);
                assertEquals(503, response.statusCode());
                assertTrue(response.body().contains("PLANNER_UNAVAILABLE"),
                        "startup failure must remain unavailable, not become a leaked busy slot");
            }
        }
    }

    @Test
    void persistentConcurrentRequestsShareOneResidentWorker() throws Exception {
        Path marker = temporary.resolve("pids");
        Path response = temporary.resolve("response.json");
        Files.writeString(response, compactFixtureWithNewline());
        Path fake = serveFake("echo $$ >> '" + marker + "'\n"
                + "printf '%s\\n' '" + READY + "'\n"
                + "while IFS= read -r line; do cat '" + response + "'; done\n");
        try (var context = RouteHttpTest.startPersistent(fake.toString(), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
            RouteHttpTest.awaitReady(context);
            var pool = Executors.newFixedThreadPool(10);
            var pending = new ArrayList<Future<Integer>>();
            for (int i = 0; i < 10; i++) pending.add(pool.submit(() -> RouteHttpTest.send(context, QUERY).statusCode()));
            for (var status : pending) assertEquals(200, status.get(8, TimeUnit.SECONDS));
            pool.shutdownNow();
            assertEquals(1, Files.readAllLines(marker).size(), "10 路并发应串行复用同一个常驻 worker");
        }
    }

    @Test
    void persistentContextCloseTerminatesTheResidentWorker() throws Exception {
        Path marker = temporary.resolve("pid");
        Path response = temporary.resolve("response.json");
        Files.writeString(response, compactFixtureWithNewline());
        Path fake = serveFake("echo $$ > '" + marker + "'\n"
                + "printf '%s\\n' '" + READY + "'\n"
                + "while IFS= read -r line; do cat '" + response + "'; done\n");
        long pid;
        try (var context = RouteHttpTest.startPersistent(fake.toString(), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
            RouteHttpTest.awaitReady(context);
            assertEquals(200, RouteHttpTest.send(context, QUERY).statusCode());
            pid = Long.parseLong(Files.readString(marker).trim());
            assertTrue(ProcessHandle.of(pid).map(ProcessHandle::isAlive).orElse(false), "worker 应在 context 存续期间存活");
        }
        long until = System.nanoTime() + TimeUnit.SECONDS.toNanos(2);
        while (ProcessHandle.of(pid).map(ProcessHandle::isAlive).orElse(false) && System.nanoTime() < until) Thread.sleep(10);
        assertFalse(ProcessHandle.of(pid).map(ProcessHandle::isAlive).orElse(false), "@PreDestroy 必须终止常驻 worker");
    }
}
