package cn.edu.wut.commute;

import cn.edu.wut.commute.planner.execution.PlannerEventBridge;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.ArrayList;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.api.function.Executable;
import org.springframework.context.ConfigurableApplicationContext;
import tools.jackson.databind.json.JsonMapper;

import static org.junit.jupiter.api.Assertions.*;

class SharedCapacityHttpTest {
    @TempDir Path temporary;
    private static final JsonMapper JSON = JsonMapper.builder().build();
    private static final HttpClient HTTP = HttpClient.newHttpClient();
    private static final String LEGACY = "{\"origin\":\"鉴湖主楼\",\"destination\":\"博学主楼\"}";
    private static final String MANUAL = "{\"originId\":\"jh_aite\",\"destinationId\":\"nh_bohu_zhu\",\"timeMode\":\"depart_now\",\"timeValue\":null}";

    @Test
    void bothEntrancesShareTenCliSlotsAndRecoverInSameInstance() throws Exception {
        Path wrapper = temporary.resolve("planner");
        String real = RouteHttpTest.dependency("WUT_PLANNER_EXE");
        // Per-round regular files never block the driver, even if a child has exited.
        Files.writeString(wrapper, """
                #!/bin/sh
                dir=${0%/*}
                round=$(cat "$dir/round")
                : > "$dir/started-$round/$$"
                cat >/dev/null
                while [ ! -e "$dir/release-$round" ]; do sleep 0.02; done
                printf '%s\\n' '{"schema_version":"0.2","status":"NO_ROUTE","error":{"code":"NO_EDGE"}}'
                """);
        assertTrue(wrapper.toFile().setExecutable(true));
        var callers = Executors.newFixedThreadPool(12);
        try (var context = RouteHttpTest.start(wrapper.toString(), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
            // Keep A's successful FIFO drain here; B separately verifies that a failed
            // active process ends its nine waiters rather than launching them all.
            // Full manual occupancy must reject legacy too, and vice versa.
            occupyAndRelease(context, callers, 1, 0, true);
            occupyAndRelease(context, callers, 2, 10, true);
            occupyAndRelease(context, callers, 3, 5, true);
            // A final full-capacity probe covers release of the mixed round as well.
            occupyAndRelease(context, callers, 4, 5, false);

            Path replacement = temporary.resolve("real-planner");
            Files.copy(Path.of(real), replacement);
            Files.move(replacement, wrapper, java.nio.file.StandardCopyOption.REPLACE_EXISTING);
            var recovered = requestAfterCleanup(context, false);
            assertEquals(200, recovered.statusCode());
            assertEquals("cpp", recovered.headers().firstValue("X-Planner-Backend").orElse(""));
            assertEquals("campus-mm-0.5", recovered.headers().firstValue("X-Graph-Version").orElse(""));
            var result = JSON.readTree(recovered.body());
            assertEquals("OK", result.path("status").asString());
            assertEquals("campus-mm-0.5", result.path("graphVersion").asString());
            assertFalse(result.path("journeys").isEmpty());
            String best = result.path("best_journey_id").asString();
            assertFalse(best.isBlank());
            boolean recommended = false;
            for (var journey : result.path("journeys")) {
                recommended |= best.equals(journey.path("journey_id").asString());
            }
            assertTrue(recommended, "推荐必须命中实际候选");
        } finally {
            callers.shutdownNow();
            assertTrue(callers.awaitTermination(10, TimeUnit.SECONDS));
        }
    }

    private void occupyAndRelease(ConfigurableApplicationContext context, ExecutorService callers,
            int round, int legacyCount, boolean verifyOverflow) throws Exception {
        Path markers = Files.createDirectory(temporary.resolve("started-" + round));
        Path release = temporary.resolve("release-" + round);
        Files.writeString(temporary.resolve("round"), Integer.toString(round));
        var events = new PlannerEventBridge(context);
        long cursor = events.cursor();
        var pending = new ArrayList<Future<HttpResponse<String>>>();
        Throwable primaryFailure = null;
        try {
            for (int i = 0; i < 10; i++) {
                final boolean legacy = i < legacyCount;
                pending.add(callers.submit(() -> requestAfterCleanup(context, legacy)));
            }
            var admitted = events.await(cursor, "ADMITTED", 10, 4);
            var full = admitted.get(9);
            assertEquals(10, full.occupied());
            assertEquals(9, full.waiting());
            assertEquals(1, full.executing());
            long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(2);
            while (started(markers) < 1 && System.nanoTime() < deadline) Thread.sleep(2);
            assertEquals(1, started(markers), "满额时只能有一个执行进程");
            // Both overflows belong to this same saturated round, not separate instances.
            if (verifyOverflow) {
                var legacyOverflow = callers.submit(() -> assertBusyWithoutStarting(context, true, markers));
                var manualOverflow = callers.submit(() -> assertBusyWithoutStarting(context, false, markers));
                assertAll(() -> legacyOverflow.get(8, TimeUnit.SECONDS),
                        () -> manualOverflow.get(8, TimeUnit.SECONDS));
                assertEquals(1, started(markers), "两个入口拒绝后均不得增加进程");
            }
        } catch (Exception | AssertionError failure) {
            primaryFailure = failure;
            throw failure;
        } finally {
            Files.createFile(release);
            // Drain every task under one deadline, preserving any original assertion failure.
            long cleanupDeadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(10);
            try {
                assertAll(pending.stream().map(result -> (Executable) () -> assertEquals(200,
                        result.get(Math.max(1, cleanupDeadline - System.nanoTime()), TimeUnit.NANOSECONDS).statusCode(),
                        "受控进程应成功交接并释放席位")));
            } catch (AssertionError cleanupFailure) {
                if (primaryFailure == null) throw cleanupFailure;
                primaryFailure.addSuppressed(cleanupFailure);
            }
        }
        var released = events.await(cursor, "RELEASED", 10, 10);
        assertEquals(0, released.get(9).occupied());
        assertEquals(10, released.stream().map(PlannerEventBridge.Event::leaseId).distinct().count());
        var all = events.after(cursor);
        assertTrue(all.stream().allMatch(e -> e.executing() <= 1));
        assertEquals(10, started(markers));
    }

    private static long started(Path markers) throws Exception {
        try (var files = Files.list(markers)) { return files.count(); }
    }

    private static Void assertBusyWithoutStarting(ConfigurableApplicationContext context,
            boolean legacy, Path markers) throws Exception {
        long start = System.nanoTime();
        var response = request(context, legacy);
        long elapsed = System.nanoTime() - start;
        assertEquals(503, response.statusCode());
        assertEquals("PLANNER_BUSY", JSON.readTree(response.body()).path("error").path("code").asString());
        assertTrue(elapsed <= TimeUnit.MILLISECONDS.toNanos(500), "满额拒绝应在 500ms 内完成");
        assertEquals(1, started(markers), "拒绝不得启动新进程");
        return null;
    }

    private static HttpResponse<String> requestAfterCleanup(ConfigurableApplicationContext context,
            boolean legacy) throws Exception {
        // Responses can precede asynchronous process reaping. Retry only structured BUSY,
        // never other failures; admission events establish occupancy and child markers
        // independently confirm that exactly one native execution has started.
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(4);
        HttpResponse<String> response;
        do {
            response = request(context, legacy);
            if (response.statusCode() != 503 || !"PLANNER_BUSY".equals(
                    JSON.readTree(response.body()).path("error").path("code").asString())) return response;
            TimeUnit.MILLISECONDS.sleep(10);
        } while (System.nanoTime() < deadline);
        return response;
    }

    private static HttpResponse<String> request(ConfigurableApplicationContext context, boolean legacy) throws Exception {
        String path = legacy ? "/api/route-queries" : "/api/v1/route-queries";
        var request = HttpRequest.newBuilder(URI.create("http://localhost:"
                + context.getEnvironment().getProperty("local.server.port") + path))
                .timeout(Duration.ofSeconds(7)).header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(legacy ? LEGACY : MANUAL)).build();
        return HTTP.send(request, HttpResponse.BodyHandlers.ofString());
    }
}
