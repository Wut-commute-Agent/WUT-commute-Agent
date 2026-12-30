package cn.edu.wut.commute;

import java.nio.file.Files;
import java.nio.file.Path;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import tools.jackson.databind.json.JsonMapper;
import static org.junit.jupiter.api.Assertions.*;

/** Real HTTP is the seam; only the external process is replaced for fault cases. */
class HttpContractTest {
    private static final JsonMapper JSON = JsonMapper.builder().build();
    @TempDir Path temporary;

    @Test
    void arbitraryExceptionReasonsAndHeadersNeverBecomePublicDiagnosticsOrLogs() throws Exception {
        var app = new org.springframework.boot.SpringApplication(CommuteBrainApplication.class,
                cn.edu.wut.httpcontract.UnsafeFailureController.class);
        app.addInitializers(ctx -> ctx.getEnvironment().getPropertySources().addFirst(
                new org.springframework.core.env.MapPropertySource("contract", java.util.Map.of(
                        "server.port", "0", "wut.planner.exe", "", "wut.planner.graph", "",
                        "spring.main.banner-mode", "off"))));
        try (var context = app.run()) {
            var root = (ch.qos.logback.classic.Logger) org.slf4j.LoggerFactory.getLogger(org.slf4j.Logger.ROOT_LOGGER_NAME);
            var captured = new ch.qos.logback.core.read.ListAppender<ch.qos.logback.classic.spi.ILoggingEvent>();
            captured.start();
            root.addAppender(captured);
            try {
                var response = ManualQueryHttpTest.request(context, "/contract-failure", null);
                assertEquals(400, response.statusCode());
                assertEquals("请检查查询地点和时间", JSON.readTree(response.body()).path("message").asString());
                assertFalse(response.body().contains("PRIVATE_"));
                String id = response.headers().firstValue("X-Request-Id").orElseThrow();
                assertEquals(id, JSON.readTree(response.body()).path("requestId").asString());
                var unexpected = ManualQueryHttpTest.request(context, "/contract-unexpected", null);
                assertEquals(503, unexpected.statusCode());
                assertEquals("PLANNER_UNAVAILABLE", JSON.readTree(unexpected.body()).path("code").asString());
                assertEquals("规划服务或数据不可用", JSON.readTree(unexpected.body()).path("message").asString());
                String unexpectedId = unexpected.headers().firstValue("X-Request-Id").orElseThrow();
                assertEquals(unexpectedId, JSON.readTree(unexpected.body()).path("requestId").asString());
                for (String correlated : java.util.List.of(id, unexpectedId)) {
                    assertTrue(captured.list.stream().anyMatch(e -> e.getFormattedMessage().contains(correlated)));
                }
                for (String[] fault : new String[][] {
                        {"UNAVAILABLE", "503", "规划服务或数据不可用"}, {"BUSY", "503", "规划服务繁忙，请稍后重试"},
                        {"TIMEOUT", "504", "路线计算超时，请稍后重试"}, {"INTERRUPTED", "503", "路线计算已中断，请重试"},
                        {"INVALID_RESPONSE", "502", "规划结果异常，请稍后重试"}}) {
                    var classified = ManualQueryHttpTest.request(context, "/contract-category/" + fault[0], null);
                    assertEquals(Integer.parseInt(fault[1]), classified.statusCode());
                    assertError(classified, "PLANNER_" + fault[0]);
                    assertEquals(fault[2], JSON.readTree(classified.body()).path("message").asString());
                }
                for (int status : new int[] {400, 405, 415}) {
                    var errorResponse = ManualQueryHttpTest.request(context, "/contract-error-response/" + status, null);
                    assertAll("ErrorResponse headers are untrusted for status " + status,
                            () -> assertEquals(status, errorResponse.statusCode()),
                            () -> assertError(errorResponse, status == 400 ? "INVALID_INPUT" : "REQUEST_FAILED"),
                            () -> assertEquals(status == 400 ? "请检查查询地点和时间" : "规划结果异常，请稍后重试",
                                    JSON.readTree(errorResponse.body()).path("message").asString()),
                            () -> assertFalse(errorResponse.body().contains("PRIVATE_")),
                            () -> assertFalse(errorResponse.headers().map().toString().contains("PRIVATE_")),
                            () -> assertTrue(errorResponse.headers().firstValue("X-Private-Diagnostic").isEmpty()),
                            () -> assertTrue(errorResponse.headers().firstValue("X-Planner-Backend").isEmpty()),
                            () -> assertTrue(errorResponse.headers().firstValue("X-Graph-Version").isEmpty()),
                            () -> assertEquals(status == 405 ? java.util.List.of("POST") : java.util.List.of(),
                                    errorResponse.headers().allValues("Allow")),
                            () -> assertEquals(status == 415 ? java.util.List.of("application/json") : java.util.List.of(),
                                    errorResponse.headers().allValues("Accept")));
                    String generatedId = JSON.readTree(errorResponse.body()).path("requestId").asString();
                    assertEquals(java.util.List.of(generatedId), errorResponse.headers().allValues("X-Request-Id"));
                    assertTrue(captured.list.stream().anyMatch(e -> e.getFormattedMessage().contains(generatedId)));
                }
                for (var event : captured.list) {
                    assertFalse(event.getFormattedMessage().contains("PRIVATE_"));
                    assertNull(event.getThrowableProxy());
                }
            } finally {
                root.detachAppender(captured);
                captured.stop();
            }
        }
    }

    @Test
    void plannerWarningsNeverBecomeUnfilteredPublicDiagnosticsOrLogs() throws Exception {
        var wire = (tools.jackson.databind.node.ObjectNode) JSON.readTree(RouteHttpTest.fixture());
        wire.putArray("warnings").add("结果不含实时数据（无实时到站/路况）")
                .add("PRIVATE_WARNING /private/path --command token=secret trip=private");
        String response = JSON.writeValueAsString(wire);
        Path executable = temporary.resolve("warning-planner");
        Files.writeString(executable, "#!/bin/sh\nif [ \"$1\" = --serve ]; then\n"
                + "printf '%s\\n' '{\"ready\":true,\"schema_version\":\"0.2\",\"graph_version\":\"campus-mm-0.5\"}'\n"
                + "while IFS= read -r request; do printf '%s\\n' '" + response + "'; done\n"
                + "else cat >/dev/null; printf '%s\\n' '" + response + "'; fi\n");
        assertTrue(executable.toFile().setExecutable(true));
        for (String mode : new String[]{"cli", "persistent"}) {
            try (var context = RouteHttpTest.start(executable.toString(), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"), null, mode)) {
                var root = (ch.qos.logback.classic.Logger) org.slf4j.LoggerFactory.getLogger(org.slf4j.Logger.ROOT_LOGGER_NAME);
                var captured = new ch.qos.logback.core.read.ListAppender<ch.qos.logback.classic.spi.ILoggingEvent>();
                captured.start();
                root.addAppender(captured);
                try {
                    var old = RouteHttpTest.send(context, "{\"origin\":\"鉴湖主楼\",\"destination\":\"博学主楼\"}");
                    var manual = PlannerPersistentHttpTest.manualQuery(context,
                            "{\"originId\":\"jh_aite\",\"destinationId\":\"nh_bohu_zhu\",\"timeMode\":\"depart_now\",\"timeValue\":null}");
                    assertEquals(200, old.statusCode());
                    assertEquals(200, manual.statusCode());
                    assertFalse(old.body().contains("PRIVATE_"));
                    assertFalse(manual.body().contains("PRIVATE_"));
                    assertFalse(manual.body().contains("/private/path"));
                    assertTrue(manual.body().contains("结果不含实时数据"));
                    assertTrue(manual.body().contains("未接入实时天气"));
                    for (var event : captured.list) {
                        assertFalse(event.getFormattedMessage().contains("PRIVATE_"));
                        assertFalse(event.getFormattedMessage().contains("/private/path"));
                        assertNull(event.getThrowableProxy());
                    }
                } finally { root.detachAppender(captured); captured.stop(); }
            }
        }
    }

    @Test
    void invalidInputsOfEitherGenerationNeverInvokeTheExternalPlannerOrLeakTheirValues() throws Exception {
        Path marker = temporary.resolve("invoked");
        Path executable = temporary.resolve("planner");
        Files.writeString(executable, "#!/bin/sh\ntouch '" + marker + "'\ncat >/dev/null\nprintf bad-json\n");
        assertTrue(executable.toFile().setExecutable(true));
        var zone = java.time.ZoneOffset.ofHours(8);
        var clock = java.time.Clock.fixed(java.time.OffsetDateTime.parse("2026-12-27T08:00:00+08:00").toInstant(), zone);
        try (var context = RouteHttpTest.start(executable.toString(), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"), clock)) {
            var root = (ch.qos.logback.classic.Logger) org.slf4j.LoggerFactory.getLogger(org.slf4j.Logger.ROOT_LOGGER_NAME);
            var captured = new ch.qos.logback.core.read.ListAppender<ch.qos.logback.classic.spi.ILoggingEvent>();
            captured.start();
            root.addAppender(captured);
            try {
                for (String path : java.util.List.of("/api/route-queries", "/api/v1/route-queries")) {
                    var valid = JSON.readTree(path.contains("v1")
                            ? "{\"originId\":\"jh_aite\",\"destinationId\":\"nh_bohu_zhu\",\"timeMode\":\"depart_now\",\"timeValue\":null}"
                            : "{\"origin\":\"鉴湖主楼\",\"destination\":\"博学主楼\"}");
                    var cases = new java.util.ArrayList<String>(java.util.List.of("null", "{}", "[]", "42", "true", "\"PRIVATE_INPUT\"", "{", ""));
                    var unknown = (tools.jackson.databind.node.ObjectNode) valid.deepCopy();
                    unknown.put("PRIVATE_FIELD", "PRIVATE_INPUT /private/path --command");
                    cases.add(unknown.toString());
                    for (String field : valid.propertyNames()) {
                        for (String bad : java.util.List.of("42", "true", "[]", "{}")) {
                            var wrongType = (tools.jackson.databind.node.ObjectNode) valid.deepCopy();
                            wrongType.set(field, JSON.readTree(bad));
                            cases.add(wrongType.toString());
                        }
                    }
                    for (String field : path.contains("v1") ? java.util.List.of("originId", "destinationId", "timeMode") : java.util.List.of("origin", "destination")) {
                        for (String bad : java.util.List.of("null", "\"\"", "\"PRIVATE_INPUT\"")) {
                            var wrongValue = (tools.jackson.databind.node.ObjectNode) valid.deepCopy();
                            wrongValue.set(field, JSON.readTree(bad));
                            cases.add(wrongValue.toString());
                        }
                    }
                    if (path.contains("v1")) {
                        for (String time : java.util.List.of("null", "\"PRIVATE_TIME\"", "\"2026-12-27T09:00:00\"", "\"2026-12-27T01:00:00Z\"", "\"2026-12-27T07:59:00+08:00\"", "\"2026-12-30T08:00:01+08:00\"")) {
                            var wrongTime = (tools.jackson.databind.node.ObjectNode) valid.deepCopy();
                            wrongTime.put("timeMode", "arrive_by");
                            wrongTime.set("timeValue", JSON.readTree(time));
                            cases.add(wrongTime.toString());
                        }
                    }
                    for (String input : cases) {
                        var response = ManualQueryHttpTest.request(context, path, input);
                        assertEquals(400, response.statusCode(), path + " input shape rejected");
                        assertError(response, "INVALID_INPUT");
                        assertFalse(Files.exists(marker), "Rejected input cannot start C++");
                        assertFalse(response.body().contains("PRIVATE_"));
                    }
                }
                for (var event : captured.list) {
                    String text = event.getFormattedMessage() + event.getMDCPropertyMap() + event.getKeyValuePairs();
                    assertNull(event.getThrowableProxy());
                    for (String forbidden : java.util.List.of("PRIVATE_", "jh_aite", "nh_bohu_zhu", "鉴湖主楼", "博学主楼", temporary.toString())) {
                        assertFalse(text.contains(forbidden), "Diagnostics must contain categories, not trips or input");
                    }
                }
            } finally {
                root.detachAppender(captured);
                captured.stop();
            }
        }
    }

    @Test
    void frameworkRejectionsKeepTheirStatusWithoutLeakingRequestPaths() throws Exception {
        try (var context = RouteHttpTest.start("", "")) {
            for (String[] request : new String[][] {{"/api/route-queries", "405"}, {"/PRIVATE_PATH", "404"}}) {
                var response = ManualQueryHttpTest.request(context, request[0], null);
                assertEquals(Integer.parseInt(request[1]), response.statusCode());
                assertError(response, "REQUEST_FAILED");
                assertFalse(response.body().contains("PRIVATE_"));
                if (response.statusCode() == 405) assertTrue(response.headers().firstValue("Allow").orElse("").contains("POST"));
            }
            var request = java.net.http.HttpRequest.newBuilder(java.net.URI.create("http://localhost:"
                    + context.getEnvironment().getProperty("local.server.port") + "/api/route-queries"))
                    .header("Content-Type", "text/plain").header("X-Request-Id", "PRIVATE_CLIENT_ID")
                    .POST(java.net.http.HttpRequest.BodyPublishers.ofString("PRIVATE_INPUT")).build();
            var response = java.net.http.HttpClient.newHttpClient().send(request, java.net.http.HttpResponse.BodyHandlers.ofString());
            assertEquals(415, response.statusCode());
            assertTrue(response.headers().firstValue("Accept").orElse("").contains("application/json"));
            assertError(response, "REQUEST_FAILED");
            assertFalse(response.body().contains("PRIVATE_"));
            assertNotEquals("PRIVATE_CLIENT_ID", response.headers().firstValue("X-Request-Id").orElseThrow());
        }
    }

    private static void assertError(java.net.http.HttpResponse<String> response, String code) {
        var body = JSON.readTree(response.body());
        assertEquals(java.util.Set.of("status", "code", "message", "requestId", "error"), java.util.Set.copyOf(body.propertyNames()));
        assertEquals("ERROR", body.path("status").asString());
        assertEquals(code, body.path("code").asString());
        assertEquals(code, body.at("/error/code").asString());
        assertTrue(body.path("message").isString());
        assertEquals(body.path("message"), body.at("/error/message"));
        String id = response.headers().firstValue("X-Request-Id").orElseThrow();
        java.util.UUID.fromString(id);
        assertEquals(id, body.path("requestId").asString());
    }

    @Test
    void legacyUnknownFieldsCannotStartThePlanner() throws Exception {
        Path marker = temporary.resolve("invoked");
        Path executable = temporary.resolve("planner");
        Files.writeString(executable, "#!/bin/sh\ntouch '" + marker + "'\ncat >/dev/null\nprintf bad-json\n");
        assertTrue(executable.toFile().setExecutable(true));
        try (var context = RouteHttpTest.start(executable.toString(), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
            var response = RouteHttpTest.send(context,
                    "{\"origin\":\"鉴湖主楼\",\"destination\":\"博学主楼\",\"command\":\"PRIVATE_INPUT\"}");
            assertEquals(400, response.statusCode());
            var body = JSON.readTree(response.body());
            assertEquals("INVALID_INPUT", body.path("code").asString());
            assertFalse(Files.exists(marker), "Invalid HTTP input must never invoke the planner");
        }
    }
}
