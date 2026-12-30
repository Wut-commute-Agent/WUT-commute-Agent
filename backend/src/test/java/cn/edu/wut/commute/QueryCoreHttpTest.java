package cn.edu.wut.commute;

import cn.edu.wut.commute.query.*;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.json.JsonMapper;
import static org.junit.jupiter.api.Assertions.*;

class QueryCoreHttpTest {
    @org.junit.jupiter.api.io.TempDir java.nio.file.Path temporary;

    @Test
    void hangingCliWithFullStderrIsStoppedWithinDeadline() throws Exception {
        var process = new ProcessBuilder("/bin/sh", "-c",
                "printf partial; while :; do printf '0123456789abcdef0123456789abcdef' >&2; done").start();
        try {
            assertTimeoutPreemptively(java.time.Duration.ofSeconds(3), () ->
                    assertThrows(IllegalStateException.class, () -> readFixture(process, java.time.Duration.ofMillis(200))));
            assertFalse(process.isAlive());
        } finally {
            process.destroyForcibly();
            process.waitFor(1, java.util.concurrent.TimeUnit.SECONDS);
        }
    }

    @Test
    void cliCanFinishAfterWritingMoreStderrThanAPipeCanHold() throws Exception {
        var process = new ProcessBuilder("/bin/sh", "-c",
                "i=0; while [ $i -lt 8192 ]; do printf '0123456789abcdef0123456789abcdef' >&2; i=$((i+1)); done; printf fixture").start();
        try {
            assertTimeoutPreemptively(java.time.Duration.ofSeconds(3), () ->
                    assertEquals("fixture", readFixture(process, java.time.Duration.ofSeconds(2))));
            assertFalse(process.isAlive());
        } finally {
            process.destroyForcibly();
            process.waitFor(1, java.util.concurrent.TimeUnit.SECONDS);
        }
    }

    private static String readFixture(Process process, java.time.Duration timeout) throws Exception {
        var readers = java.util.concurrent.Executors.newFixedThreadPool(2, task -> {
            var thread = new Thread(task, "cli-output-reader");
            thread.setDaemon(true);
            return thread;
        });
        long deadline = System.nanoTime() + timeout.toNanos();
        try {
            var stdout = readers.submit(() -> process.getInputStream().readAllBytes());
            var stderr = readers.submit(() -> {
                process.getErrorStream().transferTo(java.io.OutputStream.nullOutputStream());
                return null;
            });
            if (!process.waitFor(timeout.toNanos(), java.util.concurrent.TimeUnit.NANOSECONDS)) {
                throw new IllegalStateException("CLI timed out");
            }
            var bytes = stdout.get(Math.max(0, deadline - System.nanoTime()), java.util.concurrent.TimeUnit.NANOSECONDS);
            stderr.get(Math.max(0, deadline - System.nanoTime()), java.util.concurrent.TimeUnit.NANOSECONDS);
            assertEquals(0, process.exitValue());
            return new String(bytes, java.nio.charset.StandardCharsets.UTF_8);
        } catch (java.util.concurrent.TimeoutException e) {
            throw new IllegalStateException("CLI output timed out", e);
        } finally {
            if (process.isAlive()) {
                process.destroyForcibly();
                process.waitFor(1, java.util.concurrent.TimeUnit.SECONDS);
            }
            readers.shutdownNow();
        }
    }

    @Test
    void sharedCoreIsWiredAndBothHttpGenerationsPreserveItsRecommendation() throws Exception {
        // Freeze one real v0.2 response so crossing a bus departure/minute boundary between
        // calls cannot make an HTTP-projection comparison flaky. Other HTTP tests call C++ live.
        var process = new ProcessBuilder(RouteHttpTest.dependency("WUT_PLANNER_EXE"), RouteHttpTest.dependency("WUT_PLANNER_GRAPH")).start();
        try (var input = process.getOutputStream()) {
            input.write("""
                    {"origin":{"node_id":"jh_aite"},"destination":{"node_id":"nh_bohu_zhu"},"time":{"mode":"depart_now","value":null}}
                    """.getBytes(java.nio.charset.StandardCharsets.UTF_8));
        } catch (Exception e) {
            process.destroyForcibly();
            throw e;
        }
        String fixture = readFixture(process, java.time.Duration.ofSeconds(10));
        var responder = temporary.resolve("response.sh");
        java.nio.file.Files.writeString(responder, "#!/bin/sh\ncat >/dev/null\ncat <<'RESULT'\n" + fixture + "\nRESULT\n");
        assertTrue(responder.toFile().setExecutable(true));
        try (var context = RouteHttpTest.start(responder.toString(), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
            var result = assertInstanceOf(PlanningResult.Planned.class, context.getBean(RouteQuery.class).query(
                    new TripRequest(new PlaceId("jh_aite"), new PlaceId("nh_bohu_zhu"), new TravelTime.DepartNow())));
            var json = JsonMapper.builder().build();
            var manual = ManualQueryHttpTest.request(context, "/api/v1/route-queries", """
                    {"originId":"jh_aite","destinationId":"nh_bohu_zhu","timeMode":"depart_now"}
                    """);
            assertEquals(200, manual.statusCode());
            assertEquals(result.bestJourneyId(), json.readTree(manual.body()).path("best_journey_id").asString());
            var old = RouteHttpTest.send(context, """
                    {"origin":"鉴湖主楼","destination":"博学主楼"}
                    """);
            var current = ManualQueryHttpTest.request(context, "/api/v1/route-queries", """
                    {"originId":"jh_aite","destinationId":"nh_bohu_zhu","timeMode":"depart_now"}
                    """);
            assertEquals(200, old.statusCode()); assertEquals(200, current.statusCode());
            var modern = json.readTree(current.body());
            var recommended = java.util.stream.StreamSupport.stream(modern.path("journeys").spliterator(), false)
                    .filter(j -> j.path("journey_id").asString().equals(modern.path("best_journey_id").asString())).findFirst().orElseThrow();
            assertEquals(recommended.at("/summary/total_minutes").asInt(), json.readTree(old.body()).path("durationMinutes").asInt());
        }
    }
}
