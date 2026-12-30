package cn.edu.wut.commute;

import cn.edu.wut.commute.planner.execution.PlannerEventBridge;
import java.nio.file.Files;
import java.nio.file.Path;

import ch.qos.logback.classic.Logger;
import ch.qos.logback.classic.spi.ILoggingEvent;
import ch.qos.logback.core.read.ListAppender;
import org.junit.jupiter.api.Test;
import org.slf4j.LoggerFactory;
import org.junit.jupiter.api.io.TempDir;

import static org.junit.jupiter.api.Assertions.*;

class PlannerResilienceHttpTest {
    private static final String QUERY = "{\"origin\":\"鉴湖主楼\",\"destination\":\"博学主楼\"}";
    @TempDir Path temporary;

    private static String testGraph() {
        return "{\"version\":\"campus-mm-0.5\",\"nodes\":[{\"id\":\"jh_aite\",\"short_name\":\"爱特楼\",\"name\":\"爱特楼\",\"campus\":\"鉴湖校区\"},{\"id\":\"nh_bohu_zhu\",\"short_name\":\"博学主楼\",\"name\":\"博学主楼\",\"campus\":\"南湖校区\"}]}";
    }

    private Path program(String script) throws Exception {
        Path file = temporary.resolve("planner");
        Files.writeString(file, "#!/bin/sh\n" + script + "\n");
        assertTrue(file.toFile().setExecutable(true));
        return file;
    }

    @Test
    void oldEndpointRejectsExcessWorkQuicklyAndRecoversAfterTimeout() throws Exception {
        Path markers = Files.createDirectory(temporary.resolve("started"));
        Path exe = program("echo $$ > '" + markers + "/'$$\nexec sleep 30");
        Path graph = Path.of(RouteHttpTest.dependency("WUT_PLANNER_GRAPH"));
        var callers = java.util.concurrent.Executors.newFixedThreadPool(10);
        try (var context = RouteHttpTest.start(exe.toString(), graph.toString())) {
            var pending = new java.util.ArrayList<java.util.concurrent.Future<Integer>>();
            for (int i = 0; i < 10; i++) pending.add(callers.submit(() -> RouteHttpTest.send(context, QUERY).statusCode()));
            var events = new PlannerEventBridge(context);
            var admitted = events.await(0, "ADMITTED", 10, 4);
            var full = admitted.get(9);
            assertEquals(10, full.occupied());
            assertEquals(9, full.waiting());
            assertEquals(1, full.executing());
            long until = System.nanoTime() + java.util.concurrent.TimeUnit.SECONDS.toNanos(2);
            while (System.nanoTime() < until) {
                try (var files = Files.list(markers)) { if (files.count() == 1) break; }
                Thread.sleep(2);
            }
            try (var files = Files.list(markers)) { assertEquals(1, files.count()); }
            long start = System.nanoTime();
            var overflow = RouteHttpTest.send(context, QUERY);
            assertEquals(503, overflow.statusCode());
            assertTrue(overflow.body().contains("PLANNER_BUSY"));
            assertTrue(System.nanoTime() - start <= java.util.concurrent.TimeUnit.MILLISECONDS.toNanos(500), "满额应快速拒绝，不读图或排队");
            try (var files = Files.list(markers)) { assertEquals(1, files.count(), "拒绝不得启动进程"); }
            int timeouts = 0;
            int unavailable = 0;
            for (var response : pending) {
                int status = response.get(8, java.util.concurrent.TimeUnit.SECONDS);
                if (status == 504) timeouts++;
                else { assertEquals(503, status); unavailable++; }
            }
            // 07B: an executing failure ends unsent waiters as unavailable; a waiter
            // whose own deadline wins that race still has its original timeout.
            assertTrue(timeouts >= 1, "The hanging active lease must time out");
            var finished = events.await(0, "FINISHED", 10, 5);
            assertEquals(timeouts, finished.stream().filter(e -> e.outcome().equals("timeout")).count());
            assertEquals(unavailable, finished.stream().filter(e -> e.outcome().equals("unavailable")).count());
            assertEquals(10, finished.stream().map(PlannerEventBridge.Event::leaseId).distinct().count());
            var released = events.await(0, "RELEASED", 10, 5);
            assertEquals(0, released.get(9).occupied());
            assertEquals(10, released.stream().map(PlannerEventBridge.Event::leaseId).distinct().count());
            assertTrue(events.after(0).stream().allMatch(e -> e.executing() <= 1));
            try (var files = Files.list(markers)) {
                for (Path marker : files.toList()) {
                    long pid = Long.parseLong(Files.readString(marker).trim());
                    long cleanup = System.nanoTime() + java.util.concurrent.TimeUnit.SECONDS.toNanos(2);
                    while (ProcessHandle.of(pid).map(ProcessHandle::isAlive).orElse(false) && System.nanoTime() < cleanup) Thread.sleep(10);
                    assertFalse(ProcessHandle.of(pid).map(ProcessHandle::isAlive).orElse(false));
                }
            }
            Files.copy(Path.of(RouteHttpTest.dependency("WUT_PLANNER_EXE")), exe,
                    java.nio.file.StandardCopyOption.REPLACE_EXISTING);
            // The OS can reap the child before the asynchronous quota cleanup completes.
            long deadline = System.nanoTime() + java.util.concurrent.TimeUnit.SECONDS.toNanos(2);
            var recovered = RouteHttpTest.send(context, QUERY);
            while (recovered.statusCode() == 503 && recovered.body().contains("PLANNER_BUSY")
                    && System.nanoTime() < deadline) {
                Thread.sleep(10);
                recovered = RouteHttpTest.send(context, QUERY);
            }
            assertRealRecovery(recovered);
        } finally {
            callers.shutdownNow();
        }
    }

    private static void assertRealRecovery(java.net.http.HttpResponse<String> response) {
        assertEquals(200, response.statusCode());
        assertEquals("cpp", response.headers().firstValue("X-Planner-Backend").orElseThrow());
        var body = tools.jackson.databind.json.JsonMapper.builder().build().readTree(response.body());
        assertEquals("OK", body.path("status").asString());
        assertFalse(body.path("mock").asBoolean(true));
        assertTrue(body.path("durationMinutes").asInt() > 0);
        assertFalse(body.path("legs").isEmpty());
    }

    @Test
    void shortLivedPlannerCannotLeaveAnUntrackedBackgroundChild() throws Exception {
        Path marker = temporary.resolve("orphan-pid");
        Path response = temporary.resolve("response.json");
        Files.writeString(response, RouteHttpTest.fixture());
        Path exe = program("cat >/dev/null\ncat '" + response + "'\nsleep 30 >/dev/null 2>&1 &\necho $! > '" + marker + "'");
        try (var context = RouteHttpTest.start(exe.toString(), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
            assertEquals(200, RouteHttpTest.send(context, QUERY).statusCode());
            long pid = Long.parseLong(Files.readString(marker).trim());
            try {
                long until = System.nanoTime() + java.util.concurrent.TimeUnit.SECONDS.toNanos(2);
                while (ProcessHandle.of(pid).map(ProcessHandle::isAlive).orElse(false) && System.nanoTime() < until) Thread.sleep(10);
                assertFalse(ProcessHandle.of(pid).map(ProcessHandle::isAlive).orElse(false), "父进程快速退出不应漏掉后台子进程");
            } finally {
                ProcessHandle.of(pid).ifPresent(ProcessHandle::destroyForcibly);
            }
        }
    }

    @Test
    void internalRequestErrorsExitConflictsAndBrokenCandidateFieldsAre502() throws Exception {
        Path response = temporary.resolve("response.json");
        Path code = temporary.resolve("exit-code");
        Path graph = temporary.resolve("graph.json");
        Files.writeString(graph, testGraph());
        Path exe = program("cat >/dev/null\ncat '" + response + "'\nexit $(cat '" + code + "')");
        String valid = RouteHttpTest.fixture();
        try (var context = RouteHttpTest.start(exe.toString(), graph.toString())) {
            Files.writeString(response, valid);
            Files.writeString(code, "0");
            var events = new PlannerEventBridge(context);
            int completed = 1;
            assertEquals(200, RouteHttpTest.send(context, QUERY).statusCode(), "对照替身应先被认可");
            events.await(0, "RELEASED", completed, 3);
            for (String[] fault : new String[][] {
                    {valid, "2"}, {valid, "3"}, {valid, "127"},
                    {"{\"schema_version\":\"0.2\",\"status\":\"INVALID_REQUEST\",\"error\":{\"code\":\"BAD_REQUEST\",\"message\":\"/private/path\"}}", "2"},
                    {"{\"schema_version\":\"0.2\",\"status\":\"PLANNER_ERROR\",\"error\":{\"code\":\"PLANNER_ERROR\",\"message\":\"/private/path\"}}", "3"},
                    {valid.replace("\"minutes\":22", "\"minutes\":-1"), "0"},
                    {valid.replace("\"total_minutes\":22", "\"total_minutes\":0"), "0"},
                    {valid.replace("\"summary\":", "\"on_time\":\"not-an-object\",\"summary\":"), "0"},
                    {valid.replace("\"start_at\":\"2026-12-27T08:00:00+08:00\"", "\"start_at\":\"bad-time\""), "0"},
                    {valid.replace("\"arrive_at\":\"2026-12-27T08:22:00+08:00\"", "\"arrive_at\":\"2026-12-27T07:00:00+08:00\""), "0"},
                    {valid.replace("\"name\":\"爱特楼\"", "\"name\":\"爱特楼\",\"lat\":91,\"lon\":114"), "0"},
                    {valid.replace("\"mode\":\"walk\"", "\"geometry\":[[181,30]],\"mode\":\"walk\""), "0"},
                    {valid.replace("\"mode\":\"walk\"", "\"mode\":\"teleport\""), "0"},
                    {valid.replace("\"journey_id\":\"alternative\"", "\"journey_id\":\"recommended\""), "0"},
                    {"", "0"}, {"bad-json", "0"}}) {
                Files.writeString(response, fault[0]);
                Files.writeString(code, fault[1]);
                var result = RouteHttpTest.send(context, QUERY);
                assertEquals(502, result.statusCode());
                assertTrue(result.body().contains("PLANNER_INVALID_RESPONSE"));
                assertFalse(result.body().contains("/private/path"));
                events.await(0, "RELEASED", ++completed, 3); // A 502 response is not resource-exit confirmation.
            }
            Files.writeString(response, valid);
            Files.writeString(code, "0");
            assertEquals(200, RouteHttpTest.send(context, QUERY).statusCode(), "故障消失后不得漏名额");
        }
    }

    @Test
    void trailingJsonIsNotAValidPlannerMessage() throws Exception {
        var cli = new TestPlanner(Path.of(RouteHttpTest.dependency("WUT_PLANNER_EXE")),
                Path.of(RouteHttpTest.dependency("WUT_PLANNER_GRAPH")));
        String valid = tools.jackson.databind.json.JsonMapper.builder().build()
                .writeValueAsString(cli.departNow("jh_aite", "nh_bohu_zhu"));
        Path response = temporary.resolve("response.json");
        Files.writeString(response, valid + " {}");
        Path exe = program("cat >/dev/null\ncat '" + response + "'");
        try (var context = RouteHttpTest.start(exe.toString(), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
            assertEquals(502, RouteHttpTest.send(context, QUERY).statusCode());
        }
    }

    @Test
    void unreadableHttpInputAlsoHasStableCategoryWithoutStartingPlanner() throws Exception {
        try (var context = RouteHttpTest.start("", "")) {
            var response = RouteHttpTest.send(context, "{");
            assertEquals(400, response.statusCode());
            assertTrue(response.body().contains("INVALID_INPUT"));
        }
    }

    @Test
    void errorsHaveStableCategoriesAndCorrelatableSanitizedDiagnostics() throws Exception {
        Path exe = program("echo 'private path: /internal/secret' >&2\nprintf 'bad-json'");
        try (var context = RouteHttpTest.start(exe.toString(), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
            var response = RouteHttpTest.send(context, QUERY);
            assertEquals(502, response.statusCode());
            var json = tools.jackson.databind.json.JsonMapper.builder().build().readTree(response.body());
            assertEquals("PLANNER_INVALID_RESPONSE", json.path("code").asString());
            String requestId = response.headers().firstValue("X-Request-Id").orElseThrow();
            java.util.UUID.fromString(requestId);
            assertEquals(requestId, json.path("requestId").asString());
            assertFalse(response.body().contains("/internal/secret"));
            assertFalse(response.body().contains(temporary.toString()));
            assertFalse(response.body().contains("bad-json"));
        }
    }

    @Test
    void diagnosticsCorrelateTheFailureWithoutLoggingInputOrProcessDetails() throws Exception {
        Path exe = program("echo 'PRIVATE_STDERR' >&2\nprintf 'PRIVATE_RESPONSE'");
        try (var context = RouteHttpTest.start(exe.toString(), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
            var root = (Logger) LoggerFactory.getLogger(Logger.ROOT_LOGGER_NAME);
            var captured = new ListAppender<ILoggingEvent>();
            captured.start();
            root.addAppender(captured);
            try {
                var invalid = RouteHttpTest.send(context, QUERY.replace("鉴湖主楼", "PRIVATE_INPUT"));
                assertEquals(400, invalid.statusCode());
                assertFalse(invalid.body().contains("PRIVATE_INPUT"));
                var response = RouteHttpTest.send(context, QUERY);
                assertEquals(502, response.statusCode());
                String id = response.headers().firstValue("X-Request-Id").orElseThrow();
                assertTrue(captured.list.stream().anyMatch(e -> e.getFormattedMessage().contains(id)));
                for (var event : captured.list) {
                    String text = event.getFormattedMessage() + event.getMDCPropertyMap() + event.getKeyValuePairs();
                    assertNull(event.getThrowableProxy());
                    for (String forbidden : java.util.List.of("PRIVATE_", "鉴湖主楼", "博学主楼", "jh_aite",
                            "nh_bohu_zhu", temporary.toString(), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
                        assertFalse(text.contains(forbidden), "diagnostics contain restricted data");
                    }
                }
            } finally {
                root.detachAppender(captured);
                captured.stop();
            }
        }
    }

    @Test
    void outputLimitIsInclusiveAndOneExtraByteIsRejected() throws Exception {
        Path response = temporary.resolve("response.json");
        String fixture = RouteHttpTest.fixture();
        byte[] bytes = fixture.getBytes(java.nio.charset.StandardCharsets.UTF_8);
        Files.writeString(response, fixture + " ".repeat(1024 * 1024 - bytes.length));
        Path exe = program("cat >/dev/null\ncat '" + response + "'");
        try (var context = RouteHttpTest.start(exe.toString(), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
            var events = new PlannerEventBridge(context);
            assertEquals(200, RouteHttpTest.send(context, QUERY).statusCode());
            events.await(0, "RELEASED", 1, 3);
            Files.writeString(response, " ", java.nio.file.StandardOpenOption.APPEND);
            assertEquals(502, RouteHttpTest.send(context, QUERY).statusCode());
        }
    }

    @Test
    void excessiveOutputFailsPromptlyAndRecoveryUsesRealPlanner() throws Exception {
        Path exe = program("cat /dev/zero");
        try (var context = RouteHttpTest.start(exe.toString(), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
            var events = new PlannerEventBridge(context);
            long start = System.nanoTime();
            var response = RouteHttpTest.send(context, QUERY);
            assertEquals(502, response.statusCode());
            assertTrue((System.nanoTime() - start) / 1_000_000 < 4500, "输出超限不应等待超时");
            assertFalse(response.body().contains(temporary.toString()));
            events.await(0, "RELEASED", 1, 3);
            Files.copy(Path.of(RouteHttpTest.dependency("WUT_PLANNER_EXE")), exe,
                    java.nio.file.StandardCopyOption.REPLACE_EXISTING);
            assertTrue(exe.toFile().setExecutable(true));
            assertRealRecovery(RouteHttpTest.send(context, QUERY));
        }
    }
}
