package cn.edu.wut.commute;

import java.net.URI;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import org.junit.jupiter.api.Test;
import org.springframework.context.ConfigurableApplicationContext;
import tools.jackson.databind.json.JsonMapper;
import static org.junit.jupiter.api.Assertions.*;

class ManualQueryHttpTest {
    private static final JsonMapper JSON = JsonMapper.builder().build();
    @org.junit.jupiter.api.io.TempDir java.nio.file.Path temporary;
    static HttpResponse<String> request(ConfigurableApplicationContext context, String path, String body) throws Exception {
        var builder = HttpRequest.newBuilder(URI.create("http://localhost:" + context.getEnvironment().getProperty("local.server.port") + path));
        if (body == null) builder.GET();
        else builder.header("Content-Type", "application/json").POST(HttpRequest.BodyPublishers.ofString(body));
        return java.net.http.HttpClient.newHttpClient().send(builder.build(), HttpResponse.BodyHandlers.ofString());
    }
    @Test
    void realManualQueryReturnsOrderedDisplayableCandidatesWithoutClaimingPunctuality() throws Exception {
        try (var context = RouteHttpTest.start(RouteHttpTest.dependency("WUT_PLANNER_EXE"), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
            var response = request(context, "/api/v1/route-queries", """
                    {"originId":"jh_aite","destinationId":"jh_xuehai","timeMode":"depart_now","timeValue":null}
                    """);
            assertEquals(200, response.statusCode());
            assertEquals("cpp", response.headers().firstValue("X-Planner-Backend").orElse(""));
            var result = JSON.readTree(response.body());
            assertEquals("OK", result.path("status").asString());
            assertEquals("campus-mm-0.5", result.path("graphVersion").asString());
            assertFalse(result.path("journeys").isEmpty());
            boolean recommended = false;
            for (var journey : result.path("journeys")) {
                recommended |= journey.path("journey_id").asString().equals(result.path("best_journey_id").asString());
                java.time.OffsetDateTime.parse(journey.at("/summary/depart_at").asString());
                java.time.OffsetDateTime.parse(journey.at("/summary/arrive_at").asString());
                assertTrue(journey.at("/summary/total_minutes").asInt() > 0);
                assertEquals("unknown", journey.at("/on_time/level").asString());
                assertTrue(journey.at("/on_time/probability").isNull());
                assertEquals("jh_aite", journey.at("/legs/0/from/node_id").asString());
                assertFalse(journey.at("/legs/0/steps").isEmpty());
            }
            assertTrue(recommended);
            assertFalse(result.has("request_echo"), "Do not expose the planner raw request");
            assertTrue(result.path("warnings").toString().contains("天气"));
        }
    }

    @Test
    void invalidConditionsAreBadRequestsBeforePlannerAllocationEvenWhenProgramIsMissing() throws Exception {
        for (String executable : new String[] {"", "/not-installed"}) {
            try (var context = RouteHttpTest.start(executable, RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
                for (String body : new String[] {"{}", "null", "{", """
                        {"originId":"jh_aite","destinationId":"unknown","timeMode":"depart_now","timeValue":null}
                        """, """
                        {"originId":"jh_aite","destinationId":"jh_aite","timeMode":"depart_now","timeValue":null}
                        """, """
                        {"originId":"jh_aite","destinationId":"jh_xuehai","timeMode":"depart_now","timeValue":"2026-12-27"}
                        """, """
                        {"originId":"jh_aite","destinationId":"jh_xuehai","timeMode":"depart_now","weather":{}}
                        """, """
                        {"originId":"jh_aite","destinationId":"jh_xuehai","timeMode":"depart_now","graph":"/tmp/graph"}
                        """, """
                        {"originId":42,"destinationId":"jh_xuehai","timeMode":"depart_now"}
                        """}) {
                    assertEquals(400, request(context, "/api/v1/route-queries", body).statusCode(), "Invalid input must not depend on executable availability");
                }
            }
        }
    }

    @Test
    void arriveByRejectsInvalidTimeBeforePlannerUsingControllableClock() throws Exception {
        var zone = java.time.ZoneOffset.ofHours(8);
        var now = java.time.OffsetDateTime.of(2026, 12, 27, 8, 0, 0, 0, zone);
        var clock = java.time.Clock.fixed(now.toInstant(), zone);
        String past = now.minusMinutes(1).toString();
        String exact = now.plusHours(72).toString();
        String over = now.plusHours(72).plusMinutes(1).toString();
        for (String executable : new String[] {"", "/not-installed"}) {
            try (var context = RouteHttpTest.start(executable, RouteHttpTest.dependency("WUT_PLANNER_GRAPH"), clock)) {
                assertEquals(400, request(context, "/api/v1/route-queries",
                        "{\"originId\":\"jh_aite\",\"destinationId\":\"nh_bohu_zhu\",\"timeMode\":\"arrive_by\",\"timeValue\":null}").statusCode());
                assertEquals(400, request(context, "/api/v1/route-queries",
                        "{\"originId\":\"jh_aite\",\"destinationId\":\"nh_bohu_zhu\",\"timeMode\":\"depart_at\",\"timeValue\":\"" + exact + "\"}").statusCode());
                assertEquals(400, request(context, "/api/v1/route-queries",
                        "{\"originId\":\"jh_aite\",\"destinationId\":\"nh_bohu_zhu\",\"timeMode\":\"depart_now\",\"timeValue\":\"" + exact + "\"}").statusCode());
                assertEquals(400, request(context, "/api/v1/route-queries",
                        "{\"originId\":\"jh_aite\",\"destinationId\":\"nh_bohu_zhu\",\"timeMode\":\"arrive_by\",\"timeValue\":\"2026-12-27T09:00:00\"}").statusCode());
                assertEquals(400, request(context, "/api/v1/route-queries",
                        "{\"originId\":\"jh_aite\",\"destinationId\":\"nh_bohu_zhu\",\"timeMode\":\"arrive_by\",\"timeValue\":\"2026-12-27T01:00:00Z\"}").statusCode());
                assertEquals(400, request(context, "/api/v1/route-queries",
                        "{\"originId\":\"jh_aite\",\"destinationId\":\"nh_bohu_zhu\",\"timeMode\":\"arrive_by\",\"timeValue\":\"" + past + "\"}").statusCode());
                assertEquals(400, request(context, "/api/v1/route-queries",
                        "{\"originId\":\"jh_aite\",\"destinationId\":\"nh_bohu_zhu\",\"timeMode\":\"arrive_by\",\"timeValue\":\"" + over + "\"}").statusCode());
                assertEquals(503, request(context, "/api/v1/route-queries",
                        "{\"originId\":\"jh_aite\",\"destinationId\":\"nh_bohu_zhu\",\"timeMode\":\"arrive_by\",\"timeValue\":\"" + exact + "\"}").statusCode(),
                        "Exactly 72h (inclusive upper bound) must pass validation and fail only on planner availability");
            }
        }
    }

    @Test
    void realArriveByShowsDeadlineLatestDepartAndRiskLevelFromPlanner() throws Exception {
        try (var context = RouteHttpTest.start(RouteHttpTest.dependency("WUT_PLANNER_EXE"), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
            var deadline = java.time.OffsetDateTime.now(java.time.ZoneOffset.ofHours(8)).plusDays(1)
                    .withHour(8).withMinute(0).withSecond(0).withNano(0);
            var response = request(context, "/api/v1/route-queries",
                    "{\"originId\":\"jh_aite\",\"destinationId\":\"nh_bohu_zhu\",\"timeMode\":\"arrive_by\",\"timeValue\":\"" + deadline + "\"}");
            assertEquals(200, response.statusCode());
            var result = JSON.readTree(response.body());
            assertEquals("OK", result.path("status").asString());
            assertFalse(result.path("journeys").isEmpty());
            for (var journey : result.path("journeys")) {
                var onTime = journey.path("on_time");
                assertEquals(deadline.toInstant(), java.time.OffsetDateTime.parse(onTime.path("deadline").asString()).toInstant());
                assertTrue(onTime.path("latest_depart_at").isString(), "latest_depart_at must come from the planner, not be computed in Java");
                assertFalse(java.time.OffsetDateTime.parse(onTime.path("latest_depart_at").asString()).isAfter(deadline));
                assertTrue(java.util.List.of("safe", "tight", "late").contains(onTime.path("level").asString()));
                assertTrue(onTime.path("probability").isNumber());
                assertFalse(java.time.OffsetDateTime.parse(journey.at("/summary/arrive_at").asString()).isAfter(deadline));
            }
        }
    }

    @Test
    void arriveByImpossibleDeadlineIsNoRouteNotGatewayError() throws Exception {
        try (var context = RouteHttpTest.start(RouteHttpTest.dependency("WUT_PLANNER_EXE"), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
            var deadline = java.time.OffsetDateTime.now(java.time.ZoneOffset.ofHours(8)).plusMinutes(2);
            var response = request(context, "/api/v1/route-queries",
                    "{\"originId\":\"jh_aite\",\"destinationId\":\"nh_bohu_zhu\",\"timeMode\":\"arrive_by\",\"timeValue\":\"" + deadline + "\"}");
            assertEquals(200, response.statusCode());
            var result = JSON.readTree(response.body());
            assertEquals("NO_ROUTE", result.path("status").asString());
            assertEquals("DEADLINE_INFEASIBLE", result.path("error").path("code").asString());
            assertTrue(result.path("journeys").isEmpty());
            assertTrue(result.path("best_journey_id").isNull());
            assertTrue(result.path("error").path("message").asString().contains("有把握"));
            assertFalse(result.path("error").path("message").asString().contains("无法到达"),
                    "deadline infeasible must not assert unreachability");
            // The fastest reference must be surfaced as a distinct DTO, not as a recommendation.
            assertFalse(result.path("fastest_partial").isMissingNode() || result.path("fastest_partial").isNull(),
                    "fastest_partial must be present for a real planner deadline miss");
            var partial = result.path("fastest_partial");
            assertFalse(partial.path("journey_id").asString().isBlank());
            assertEquals("fastest", partial.path("label").asString());
            assertFalse(partial.path("is_best").asBoolean());
            var arrival = java.time.OffsetDateTime.parse(partial.at("/summary/arrive_at").asString());
            assertTrue(arrival.isAfter(deadline), "fastest reference must arrive after the missed deadline");
        }
    }

    @Test
    void candidateOrderAndRecommendationSurviveDtoProjectionAndAllCoordinatesAreChecked() throws Exception {
        var process = new ProcessBuilder(RouteHttpTest.dependency("WUT_PLANNER_EXE"), RouteHttpTest.dependency("WUT_PLANNER_GRAPH")).start();
        try (var input = process.getOutputStream()) {
            input.write("{\"origin\":{\"node_id\":\"jh_aite\"},\"destination\":{\"node_id\":\"jh_xuehai\"},\"time\":{\"mode\":\"depart_now\",\"value\":null}}".getBytes(java.nio.charset.StandardCharsets.UTF_8));
        }
        var original = JSON.readTree(process.getInputStream().readAllBytes());
        assertEquals(0, process.waitFor());
        var result = JSON.createObjectNode();
        for (String key : original.propertyNames()) result.set(key, original.path(key));
        var first = JSON.createObjectNode();
        var recommended = original.path("journeys").get(0);
        for (String key : recommended.propertyNames()) first.set(key, recommended.path(key));
        first.put("journey_id", "alternative-first");
        first.put("is_best", false);
        first.put("label", "alternative"); // Both v0.2 markers must agree with best_journey_id.
        first.put("secret_internal_field", "not-public");
        result.put("secret_internal_field", "not-public");
        result.set("journeys", JSON.createArrayNode().add(first).add(recommended));
        String query = "{\"originId\":\"jh_aite\",\"destinationId\":\"jh_xuehai\",\"timeMode\":\"depart_now\",\"timeValue\":null}";
        var program = temporary.resolve("fixture.sh");
        java.nio.file.Files.writeString(program, "#!/bin/sh\ncat >/dev/null\ncat <<'RESULT'\n" + result + "\nRESULT\n");
        assertTrue(program.toFile().setExecutable(true));
        try (var context = RouteHttpTest.start(program.toString(), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
            var response = request(context, "/api/v1/route-queries", query);
            assertEquals(200, response.statusCode());
            var projected = JSON.readTree(response.body());
            assertEquals(2, projected.path("journeys").size());
            assertEquals("alternative-first", projected.at("/journeys/0/journey_id").asString());
            assertEquals(projected.path("best_journey_id").asString(), projected.at("/journeys/1/journey_id").asString());
            assertFalse(projected.at("/journeys/0/is_best").asBoolean());
            assertTrue(projected.at("/journeys/1/is_best").asBoolean());
            assertFalse(response.body().contains("secret_internal_field"));

            var inconsistent = result.deepCopy();
            var summary = (tools.jackson.databind.node.ObjectNode) inconsistent.at("/journeys/1/summary");
            var arrival = java.time.OffsetDateTime.parse(summary.path("arrive_at").asString());
            summary.put("arrive_at", arrival.plusDays(1).toString());
            java.nio.file.Files.writeString(program, "#!/bin/sh\ncat >/dev/null\ncat <<'RESULT'\n" + inconsistent + "\nRESULT\n");
            assertEquals(502, request(context, "/api/v1/route-queries", query).statusCode());
        }
        String broken = result.toString().replaceFirst("\\\"lon\\\":[0-9.]+", "\\\"lon\\\":999");
        java.nio.file.Files.writeString(program, "#!/bin/sh\ncat >/dev/null\ncat <<'RESULT'\n" + broken + "\nRESULT\n");
        try (var context = RouteHttpTest.start(program.toString(), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
            assertEquals(502, request(context, "/api/v1/route-queries", query).statusCode());
        }
    }

    @Test
    void catalogAndRealPlannerUseOneSnapshotAndDetectReplacement() throws Exception {
        var graph = JSON.readTree(java.nio.file.Files.readAllBytes(java.nio.file.Path.of(RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))));
        var isolated = JSON.createObjectNode();
        for (String key : graph.propertyNames()) isolated.set(key, graph.path(key));
        for (String key : new String[] {"walk_edges", "bus_rides"}) {
            var retained = JSON.createArrayNode();
            for (var edge : graph.path(key)) {
                if (!"jh_aite".equals(edge.path("from").asString()) && !"jh_aite".equals(edge.path("to").asString())) retained.add(edge);
            }
            isolated.set(key, retained);
        }
        var file = temporary.resolve("isolated.json");
        java.nio.file.Files.write(file, JSON.writeValueAsBytes(isolated));
        try (var context = RouteHttpTest.start(RouteHttpTest.dependency("WUT_PLANNER_EXE"), file.toString())) {
            assertEquals(78, JSON.readTree(request(context, "/api/v1/places", null).body()).path("places").size());
            String query = "{\"originId\":\"jh_aite\",\"destinationId\":\"jh_xuehai\",\"timeMode\":\"depart_now\",\"timeValue\":null}";
            var response = request(context, "/api/v1/route-queries", query);
            assertEquals(200, response.statusCode());
            assertEquals("NO_ROUTE", JSON.readTree(response.body()).path("status").asString());
            assertTrue(JSON.readTree(response.body()).path("journeys").isEmpty());
            // Snapshot swapping underneath a running app is not a valid update operation.
            java.nio.file.Files.writeString(file, "{}");
            assertEquals(503, request(context, "/api/v1/route-queries", query).statusCode());
            assertEquals(503, request(context, "/api/v1/places", null).statusCode());
        }
    }

    @Test
    void catalogOnlyOffersSnapshotPlanningNodesWithCampusNames() throws Exception {
        try (var context = RouteHttpTest.start(RouteHttpTest.dependency("WUT_PLANNER_EXE"), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
            var response = request(context, "/api/v1/places", null);
            assertEquals(200, response.statusCode());
            var catalog = JSON.readTree(response.body());
            assertEquals("campus-mm-0.5", catalog.path("graphVersion").asString());
            assertEquals(78, catalog.path("places").size());
            boolean aite = false;
            for (var place : catalog.path("places")) {
                assertFalse(place.path("id").asString().isBlank());
                assertFalse(place.path("name").asString().isBlank());
                assertFalse(place.path("campus").asString().isBlank());
                assertFalse(place.path("name").asString().contains("鉴湖大门"));
                if (place.path("id").asString().equals("jh_aite")) {
                    aite = true;
                    assertEquals("爱特楼", place.path("name").asString());
                    assertEquals("鉴湖校区", place.path("campus").asString());
                }
            }
            assertTrue(aite);
        }
    }
}
