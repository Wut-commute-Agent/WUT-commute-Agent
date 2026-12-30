package cn.edu.wut.commute;

import java.nio.file.Files;
import java.nio.file.Path;
import java.time.OffsetDateTime;
import java.util.Set;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
import static org.junit.jupiter.api.Assertions.*;

class HttpCompatibilityTest {
    private static final JsonMapper JSON = JsonMapper.builder().build();
    @TempDir Path temporary;

    @Test
    void catalogReadinessAndBothRealQueryGenerationsKeepTheirPublicContract() throws Exception {
        try (var context = RouteHttpTest.start(RouteHttpTest.dependency("WUT_PLANNER_EXE"), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
            var directory = ManualQueryHttpTest.request(context, "/api/v1/places", null);
            assertEquals(200, directory.statusCode());
            var places = JSON.readTree(directory.body());
            fields(places, "graphVersion", "places");
            assertEquals("campus-mm-0.5", places.path("graphVersion").asString());
            assertTrue(places.path("places").isArray());
            assertEquals(78, places.path("places").size());
            for (var place : places.path("places")) {
                fields(place, "id", "name", "campus");
                for (String field : place.propertyNames()) assertTrue(place.path(field).isString());
            }
            var ready = RouteHttpTest.send(context, null);
            assertEquals(200, ready.statusCode());
            var readiness = JSON.readTree(ready.body());
            fields(readiness, "ready", "backend", "graphVersion");
            assertTrue(readiness.path("ready").isBoolean());
            assertTrue(readiness.path("ready").asBoolean());
            assertEquals("cpp", readiness.path("backend").asString());
            assertEquals(places.path("graphVersion"), readiness.path("graphVersion"));

            for (String[] direction : new String[][] {
                    {"jh_aite", "nh_bohu_zhu", "鉴湖主楼", "博学主楼"},
                    {"nh_bohu_zhu", "jh_aite", "博学主楼", "鉴湖主楼"}}) {
                var modern = ManualQueryHttpTest.request(context, "/api/v1/route-queries", "{\"originId\":\"" + direction[0]
                        + "\",\"destinationId\":\"" + direction[1] + "\",\"timeMode\":\"depart_now\",\"timeValue\":null}");
                assertEquals(200, modern.statusCode());
                assertHeaders(modern, places.path("graphVersion").asString());
                var current = JSON.readTree(modern.body());
                fields(current, "status", "graphVersion", "best_journey_id", "journeys", "fastest_partial", "warnings", "error");
                assertEquals("OK", current.path("status").asString());
                assertEquals(places.path("graphVersion"), current.path("graphVersion"));
                assertTrue(current.path("best_journey_id").isString());
                assertTrue(current.path("journeys").isArray());
                assertFalse(current.path("journeys").isEmpty());
                assertTrue(current.path("fastest_partial").isNull());
                assertTrue(current.path("warnings").isArray());
                assertTrue(current.path("error").isNull());
                for (var journey : current.path("journeys")) {
                    fields(journey, "journey_id", "label", "title", "is_best", "modes", "summary", "on_time", "score", "legs", "path", "weather_adjustment", "confidence", "unverified_conditions");
                    assertTrue(journey.path("is_best").isBoolean());
                    assertEquals(journey.path("journey_id").equals(current.path("best_journey_id")), journey.path("is_best").asBoolean());
                    assertTrue(journey.path("title").isString());
                    assertTrue(journey.path("modes").isArray());
                    var summary = journey.path("summary");
                    fields(summary, "depart_at", "arrive_at", "total_minutes", "walk_minutes", "wait_minutes", "ride_minutes", "walk_meters", "boardings", "transfers", "cost_cny");
                    assertTrue(summary.path("depart_at").isString());
                    assertTrue(summary.path("arrive_at").isString());
                    OffsetDateTime.parse(summary.path("depart_at").asString());
                    OffsetDateTime.parse(summary.path("arrive_at").asString());
                    for (String field : java.util.List.of("total_minutes", "walk_minutes", "wait_minutes", "ride_minutes", "boardings", "transfers")) {
                        assertTrue(summary.path(field).isIntegralNumber(), field + " must be an integer");
                        assertTrue(summary.path(field).asInt() >= 0, field + " must be nonnegative");
                    }
                    for (String field : java.util.List.of("walk_meters", "cost_cny")) {
                        var value = summary.path(field);
                        assertTrue(value.isNull() || value.isIntegralNumber(), field + " must be an integer or null");
                        if (!value.isNull()) assertTrue(value.asInt() >= 0, field + " must be nonnegative");
                    }
                    assertTrue(summary.path("total_minutes").asInt() > 0);
                    assertEquals("unknown", journey.at("/on_time/level").asString());
                    assertTrue(journey.at("/on_time/probability").isNull());
                    var legs = journey.path("legs");
                    assertTrue(legs.isArray());
                    assertFalse(legs.isEmpty());
                    for (var leg : legs) {
                        assertTrue(leg.isObject());
                        assertTrue(leg.path("mode").isString());
                        for (String endpoint : java.util.List.of("from", "to")) {
                            assertTrue(leg.path(endpoint).isObject());
                            assertTrue(leg.path(endpoint).path("node_id").isString());
                            assertTrue(leg.path(endpoint).path("name").isString());
                        }
                        assertTrue(leg.path("minutes").isIntegralNumber());
                        assertTrue(leg.path("start_at").isString());
                        assertTrue(leg.path("end_at").isString());
                        OffsetDateTime.parse(leg.path("start_at").asString());
                        OffsetDateTime.parse(leg.path("end_at").asString());
                    }
                    assertEquals(direction[0], legs.get(0).at("/from/node_id").asString());
                    assertEquals(direction[1], legs.get(legs.size() - 1).at("/to/node_id").asString());
                }
                var legacy = RouteHttpTest.send(context, "{\"origin\":\"" + direction[2] + "\",\"destination\":\"" + direction[3] + "\"}");
                assertEquals(200, legacy.statusCode());
                assertHeaders(legacy, places.path("graphVersion").asString());
                var old = JSON.readTree(legacy.body());
                fields(old, "mock", "status", "origin", "destination", "mode", "durationMinutes", "costCny", "arriveAt", "legs");
                assertTrue(old.path("mock").isBoolean());
                assertFalse(old.path("mock").asBoolean());
                assertEquals("OK", old.path("status").asString());
                assertEquals(direction[2], old.path("origin").asString());
                assertEquals(direction[3], old.path("destination").asString());
                assertTrue(Set.of("WALK", "MIXED").contains(old.path("mode").asString()));
                assertTrue(old.path("durationMinutes").isIntegralNumber());
                assertTrue(old.path("costCny").isNull() || old.path("costCny").isIntegralNumber());
                OffsetDateTime.parse(old.path("arriveAt").asString());
                assertTrue(old.path("legs").isArray());
                assertFalse(old.path("legs").isEmpty());
                for (var leg : old.path("legs")) {
                    fields(leg, "mode", "from", "to", "minutes");
                    assertTrue(leg.path("mode").isString());
                    assertTrue(leg.path("from").isString());
                    assertTrue(leg.path("to").isString());
                    assertTrue(leg.path("minutes").isIntegralNumber());
                }
            }
        }
    }

    @Test
    void aRealDisconnectedRouteIs200BusinessNoRouteInBothGenerations() throws Exception {
        var graph = (tools.jackson.databind.node.ObjectNode) JSON.readTree(
                Files.readAllBytes(Path.of(RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))));
        for (String collection : java.util.List.of("walk_edges", "bus_rides")) {
            var retained = JSON.createArrayNode();
            for (var edge : graph.path(collection)) {
                if (!"jh_aite".equals(edge.path("from").asString()) && !"jh_aite".equals(edge.path("to").asString())) retained.add(edge);
            }
            graph.set(collection, retained);
        }
        Path isolated = temporary.resolve("isolated.json");
        Files.write(isolated, JSON.writeValueAsBytes(graph));
        try (var context = RouteHttpTest.start(RouteHttpTest.dependency("WUT_PLANNER_EXE"), isolated.toString())) {
            var old = RouteHttpTest.send(context, "{\"origin\":\"鉴湖主楼\",\"destination\":\"博学主楼\"}");
            assertEquals(200, old.statusCode());
            var legacy = JSON.readTree(old.body());
            assertEquals("NO_ROUTE", legacy.path("status").asString());
            assertFalse(legacy.path("mock").asBoolean());
            assertTrue(legacy.path("legs").isArray());
            assertTrue(legacy.path("legs").isEmpty());
            for (String absent : java.util.List.of("mode", "durationMinutes", "costCny", "arriveAt")) assertTrue(legacy.path(absent).isNull());
            var current = ManualQueryHttpTest.request(context, "/api/v1/route-queries",
                    "{\"originId\":\"jh_aite\",\"destinationId\":\"nh_bohu_zhu\",\"timeMode\":\"depart_now\"}");
            assertEquals(200, current.statusCode());
            var modern = JSON.readTree(current.body());
            assertEquals("NO_ROUTE", modern.path("status").asString());
            assertEquals("NO_EDGE", modern.at("/error/code").asString());
            assertTrue(modern.path("journeys").isArray());
            assertTrue(modern.path("journeys").isEmpty());
            assertTrue(modern.path("best_journey_id").isNull());
            assertTrue(modern.path("fastest_partial").isNull());
            assertEquals(200, RouteHttpTest.send(context, null).statusCode());
        }
    }

    @Test
    void upstreamInvalidRequestRemains502ForBothGenerationsWhileCliReadinessOnlyReportsPreconditions() throws Exception {
        Path executable = temporary.resolve("planner");
        Files.writeString(executable, """
                #!/bin/sh
                cat >/dev/null
                echo 'PRIVATE_STDERR /private/path --command jh_aite nh_bohu_zhu' >&2
                printf '{"schema_version":"0.2","status":"INVALID_REQUEST","error":{"code":"BAD_REQUEST","message":"PRIVATE_RESPONSE /private/path"}}'
                exit 2
                """);
        assertTrue(executable.toFile().setExecutable(true));
        try (var context = RouteHttpTest.start(executable.toString(), RouteHttpTest.dependency("WUT_PLANNER_GRAPH"))) {
            var events = new cn.edu.wut.commute.planner.execution.PlannerEventBridge(context);
            var old = RouteHttpTest.send(context, "{\"origin\":\"鉴湖主楼\",\"destination\":\"博学主楼\"}");
            events.await(0, "RELEASED", 1, 3);
            var current = ManualQueryHttpTest.request(context, "/api/v1/route-queries",
                    "{\"originId\":\"jh_aite\",\"destinationId\":\"nh_bohu_zhu\",\"timeMode\":\"depart_now\"}");
            for (var response : java.util.List.of(old, current)) {
                assertEquals(502, response.statusCode());
                assertEquals("PLANNER_INVALID_RESPONSE", JSON.readTree(response.body()).path("code").asString());
                assertFalse(response.body().contains("PRIVATE_"));
                assertFalse(response.body().contains(temporary.toString()));
            }
            events.await(0, "RELEASED", 2, 3);
            var ready = RouteHttpTest.send(context, null);
            // No active probe: after confirmed cleanup, CLI readiness only reports preconditions.
            assertEquals(200, ready.statusCode());
            fields(JSON.readTree(ready.body()), "ready", "backend", "graphVersion");
            assertTrue(JSON.readTree(PlannerLifecycleHttpTest.get(context, "/api/v1/health").body()).path("handshakeMs").isNull());
        }
    }

    private static void fields(JsonNode node, String... fields) {
        assertTrue(node.isObject());
        assertEquals(Set.of(fields), Set.copyOf(node.propertyNames()));
    }

    private static void assertHeaders(java.net.http.HttpResponse<String> response, String version) {
        assertEquals("cpp", response.headers().firstValue("X-Planner-Backend").orElseThrow());
        assertEquals(version, response.headers().firstValue("X-Graph-Version").orElseThrow());
        java.util.UUID.fromString(response.headers().firstValue("X-Request-Id").orElseThrow());
    }
}
