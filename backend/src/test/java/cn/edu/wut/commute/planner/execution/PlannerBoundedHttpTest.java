package cn.edu.wut.commute.planner.execution;

import cn.edu.wut.commute.CommuteBrainApplication;
import java.net.URI;
import java.net.http.*;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.SpringApplication;
import org.springframework.core.env.MapPropertySource;
import static org.junit.jupiter.api.Assertions.*;

/** Real HTTP routing, controlled native process; not a real-planner performance test. */
class PlannerBoundedHttpTest {
    @TempDir Path temporary;
    private static final HttpClient HTTP = HttpClient.newHttpClient();
    private static final String LEGACY = "{\"origin\":\"鉴湖主楼\",\"destination\":\"博学主楼\"}";
    private static final String MANUAL = "{\"originId\":\"jh_aite\",\"destinationId\":\"nh_bohu_zhu\",\"timeMode\":\"depart_now\",\"timeValue\":null}";

    static List<PlannerCli.ExecutionEvent> awaitEvents(PlannerCli<?> planner, String action, int count) throws Exception {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(3);
        List<PlannerCli.ExecutionEvent> events;
        do {
            events = planner.eventsAfter(0).stream().filter(e -> e.action().equals(action)).toList();
            if (events.size() >= count) return events;
            Thread.sleep(2);
        } while (System.nanoTime() < deadline);
        fail("Expected " + count + " " + action + " events, got " + events);
        return List.of();
    }

    private static HttpRequest request(String base, boolean manual) {
        return HttpRequest.newBuilder(URI.create(base + (manual ? "/api/v1/route-queries" : "/api/route-queries")))
                .header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(manual ? MANUAL : LEGACY)).build();
    }

    @org.junit.jupiter.params.ParameterizedTest
    @org.junit.jupiter.params.provider.ValueSource(strings = {"persistent", "cli"})
    void inFlightCrashEndsBothEntrancesWithoutReplayingNineQueuedQueries(String mode) throws Exception {
        Path release = temporary.resolve("crash");
        Path failed = temporary.resolve("failed");
        Path starts = temporary.resolve("starts");
        Path sent = temporary.resolve("sent");
        Path program = temporary.resolve("planner");
        String transaction = "echo sent >> '" + sent + "'\n"
                + "if [ ! -e '" + failed + "' ]; then\n"
                + "while [ ! -e '" + release + "' ]; do sleep 0.005; done\n"
                + "touch '" + failed + "'; exit 17\nfi\n"
                + "printf '%s\\n' '{\"schema_version\":\"0.2\",\"status\":\"NO_ROUTE\",\"error\":{\"code\":\"NO_EDGE\"}}'\n";
        Files.writeString(program, "#!/bin/sh\necho $$ >> '" + starts + "'\n" + (mode.equals("persistent")
                ? "printf '%s\\n' '{\"ready\":true,\"schema_version\":\"0.2\",\"graph_version\":\"campus-mm-0.5\"}'\nwhile IFS= read -r line; do\n" + transaction + "done\n"
                : "cat >/dev/null\n" + transaction));
        assertTrue(program.toFile().setExecutable(true));
        var app = new SpringApplication(CommuteBrainApplication.class);
        app.addInitializers(ctx -> ctx.getEnvironment().getPropertySources().addFirst(new MapPropertySource("crash-test", Map.of(
                "server.port", "0", "spring.main.banner-mode", "off", "wut.planner.exe", program.toString(),
                "wut.planner.graph", Objects.requireNonNull(System.getenv("WUT_PLANNER_GRAPH")), "wut.planner.mode", mode))));
        try (var context = app.run()) {
            PlannerCli<?> planner = context.getBean(PlannerCli.class);
            long readyBy = System.nanoTime() + TimeUnit.SECONDS.toNanos(10);
            while (!planner.available() && System.nanoTime() < readyBy) Thread.sleep(2);
            assertTrue(planner.available());
            String base = "http://localhost:" + context.getEnvironment().getProperty("local.server.port");
            var pending = new ArrayList<CompletableFuture<HttpResponse<String>>>();
            var elapsed = new CopyOnWriteArrayList<Long>();
            try {
                for (int i = 0; i < 10; i++) {
                    long entered = System.nanoTime();
                    pending.add(HTTP.sendAsync(request(base, i % 2 == 0), HttpResponse.BodyHandlers.ofString())
                            .thenApply(response -> { elapsed.add(System.nanoTime() - entered); return response; }));
                    awaitEvents(planner, "ADMITTED", i + 1);
                }
                long nativeBy = System.nanoTime() + TimeUnit.SECONDS.toNanos(2);
                while (!Files.exists(sent) && System.nanoTime() < nativeBy) Thread.sleep(2);
                assertTrue(Files.exists(sent));
                Files.writeString(release, "go");
                for (int i = 0; i < 10; i++) {
                    var response = pending.get(i).get(2, TimeUnit.SECONDS);
                    assertEquals(i == 0 ? 502 : 503, response.statusCode());
                    assertTrue(response.body().contains(i == 0 ? "PLANNER_INVALID_RESPONSE" : "PLANNER_UNAVAILABLE"));
                }
                assertEquals(10, elapsed.size());
                assertTrue(elapsed.stream().allMatch(n -> n < TimeUnit.SECONDS.toNanos(5)));
                System.out.printf("fault-http-crash mode=%s requests=10 max_response_ms=%.3f%n", mode,
                        elapsed.stream().mapToLong(Long::longValue).max().orElseThrow() / 1_000_000.0);
                for (String action : List.of("FINISHED", "RELEASED")) {
                    var completed = awaitEvents(planner, action, 10);
                    assertEquals(10, completed.size());
                    assertEquals(10, completed.stream().map(PlannerCli.ExecutionEvent::leaseId).distinct().count());
                }
                assertEquals(1, awaitEvents(planner, "STARTED", 1).size());
                var metrics = planner.metrics();
                assertEquals(10, metrics.requests());
                assertEquals(1, metrics.outcomes().get("invalid_response"));
                assertEquals(9, metrics.outcomes().get("unavailable"));
                assertEquals(10, metrics.queue().samples());
                assertEquals(1, metrics.execution().samples());
                assertEquals(1, metrics.crashes());
                assertEquals(0, metrics.occupied());
                readyBy = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
                while (!planner.available() && System.nanoTime() < readyBy) Thread.sleep(2);
                assertTrue(planner.available());
                assertEquals(1, Files.readAllLines(sent).size());
                assertEquals(mode.equals("persistent") ? 2 : 1, Files.readAllLines(starts).size());
                assertEquals(200, HTTP.send(request(base, true), HttpResponse.BodyHandlers.ofString()).statusCode());
                assertEquals(2, Files.readAllLines(sent).size(), "Only a new explicit query may run after recovery");
            } finally {
                Files.writeString(release, "go");
                pending.forEach(f -> f.cancel(true));
            }
        }
    }

    @org.junit.jupiter.params.ParameterizedTest
    @org.junit.jupiter.params.provider.CsvSource({"persistent,0.5,WUT_PLANNER_GRAPH", "cli,0.5,WUT_PLANNER_GRAPH",
            "persistent,0.6,WUT_PLANNER_GRAPH_06", "cli,0.6,WUT_PLANNER_GRAPH_06"})
    void sharedCapacityAcrossBothMaps(String mode, String version, String graphVariable) throws Exception {
        String graph = Objects.requireNonNull(System.getenv(graphVariable));
        Path release = temporary.resolve("release");
        Path starts = temporary.resolve("starts");
        Path sent = temporary.resolve("sent");
        Path program = temporary.resolve("planner");
        String result = "printf '%s\\n' '{\"schema_version\":\"0.2\",\"status\":\"NO_ROUTE\",\"error\":{\"code\":\"NO_EDGE\"}}'\n";
        String gate = "echo $$ >> '" + sent + "'\nwhile [ ! -e '" + release + "' ]; do sleep 0.005; done\n" + result;
        Files.writeString(program, "#!/bin/sh\necho $$ >> '" + starts + "'\n" + (mode.equals("persistent")
                ? "printf '%s\\n' '{\"ready\":true,\"schema_version\":\"0.2\",\"graph_version\":\"campus-mm-" + version + "\"}'\nwhile IFS= read -r line; do\n" + gate + "done\n"
                : "cat >/dev/null\n" + gate));
        assertTrue(program.toFile().setExecutable(true));
        var app = new SpringApplication(CommuteBrainApplication.class);
        app.addInitializers(ctx -> ctx.getEnvironment().getPropertySources().addFirst(new MapPropertySource("bounded-test", Map.of(
                "server.port", "0", "spring.main.banner-mode", "off", "wut.planner.exe", program.toString(),
                "wut.planner.graph", graph, "wut.planner.mode", mode))));
        try (var context = app.run()) {
            PlannerCli<?> planner = context.getBean(PlannerCli.class);
            long readyBy = System.nanoTime() + TimeUnit.SECONDS.toNanos(10);
            while (!planner.available() && System.nanoTime() < readyBy) Thread.sleep(2);
            assertTrue(planner.available());
            String base = "http://localhost:" + context.getEnvironment().getProperty("local.server.port");
            var pending = new ArrayList<CompletableFuture<HttpResponse<String>>>();
            try {
                for (int i = 0; i < 10; i++) {
                    pending.add(HTTP.sendAsync(request(base, i % 2 == 0), HttpResponse.BodyHandlers.ofString()));
                    awaitEvents(planner, "ADMITTED", i + 1);
                }
                awaitEvents(planner, "STARTED", 1);
                var snapshot = planner.eventsAfter(0);
                var full = snapshot.get(snapshot.size() - 1);
                assertEquals(10, full.occupied());
                assertEquals(9, full.waiting());
                assertEquals(1, full.executing());
                int processCount = 1;
                long nativeBy = System.nanoTime() + TimeUnit.SECONDS.toNanos(2);
                while ((!Files.exists(sent) || Files.readAllLines(sent).size() < processCount) && System.nanoTime() < nativeBy)
                    Thread.sleep(2);
                assertEquals(processCount, Files.readAllLines(sent).size(), "Native gate must confirm the single execution before rejection");
                long started = System.nanoTime();
                var busy = HTTP.send(request(base, false), HttpResponse.BodyHandlers.ofString());
                long busyNanos = System.nanoTime() - started;
                assertTrue(busyNanos <= TimeUnit.MILLISECONDS.toNanos(500));
                System.out.printf("bounded-capacity graph=%s mode=%s occupied=%d waiting=%d executing=%d busy_ms=%.3f%n",
                        version, mode, full.occupied(), full.waiting(), full.executing(), busyNanos / 1_000_000.0);
                assertEquals(503, busy.statusCode());
                assertTrue(busy.body().contains("PLANNER_BUSY"));
                var rejected = awaitEvents(planner, "REJECTED", 1).get(0);
                assertEquals("busy", rejected.outcome());
                assertEquals(0, rejected.leaseId(), "Rejection must not allocate a lease");
                assertEquals(10, rejected.occupied());
                assertEquals(1, Files.readAllLines(starts).size());
                var busyMetrics = planner.metrics();
                assertEquals(1, busyMetrics.requests());
                assertEquals(1, busyMetrics.outcomes().get("busy"));
                assertEquals(10, busyMetrics.peakOccupied());
                assertEquals(9, busyMetrics.peakWaiting());
                assertEquals(1, busyMetrics.peakExecuting());
                Files.createFile(release);
                for (var response : pending) assertEquals(200, response.get(5, TimeUnit.SECONDS).statusCode());
                var released = awaitEvents(planner, "RELEASED", 10);
                assertEquals(0, released.get(9).occupied());
                var completedMetrics = planner.metrics();
                assertEquals(11, completedMetrics.requests());
                assertEquals(10, completedMetrics.outcomes().get("success"));
                assertEquals(10, completedMetrics.queue().samples());
                assertEquals(10, completedMetrics.execution().samples());
                assertEquals(11, completedMetrics.total().samples());
                assertEquals(0, completedMetrics.occupied());
                var admitted = awaitEvents(planner, "ADMITTED", 10).stream().map(PlannerCli.ExecutionEvent::leaseId).toList();
                var executed = awaitEvents(planner, "STARTED", 10).stream().map(PlannerCli.ExecutionEvent::leaseId).toList();
                assertEquals(admitted, executed, "Execution must follow the atomic successful admission order");
                assertEquals(10, new HashSet<>(released.stream().map(PlannerCli.ExecutionEvent::leaseId).toList()).size());
                for (var event : planner.eventsAfter(0)) {
                    assertTrue(event.occupied() >= 0 && event.occupied() <= 10);
                    assertTrue(event.waiting() >= 0 && event.waiting() <= 9);
                    assertTrue(event.executing() >= 0 && event.executing() <= 1);
                }
                assertEquals(200, HTTP.send(request(base, true), HttpResponse.BodyHandlers.ofString()).statusCode());
            } finally {
                Files.writeString(release, "");
                pending.forEach(f -> f.cancel(true));
            }
        }
    }
}
