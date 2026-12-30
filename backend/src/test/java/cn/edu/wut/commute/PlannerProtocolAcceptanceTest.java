package cn.edu.wut.commute;

import java.nio.file.*;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ObjectNode;
import static org.junit.jupiter.api.Assertions.*;

/** Real CLI/serve acceptance, never a replay or Java-generated journey. No load measurement. */
class PlannerProtocolAcceptanceTest {
    private static final JsonMapper JSON = JsonMapper.builder().build();
    @TempDir Path temporary;
    private static String query(String mode, OffsetDateTime deadline) {
        return "{\"originId\":\"jh_aite\",\"destinationId\":\"nh_bohu_zhu\",\"timeMode\":\"" + mode
                + "\",\"timeValue\":" + (deadline == null ? "null" : "\"" + deadline + "\"") + "}";
    }
    @Test void realCliAndServePreserveRecommendationDeadlineMinuteAndFastestReferenceOnBothGraphs() throws Exception {
        for (String graphKey : new String[]{"WUT_PLANNER_GRAPH", "WUT_PLANNER_GRAPH_06"}) {
            String graph = RouteHttpTest.dependency(graphKey);
            String version = graphKey.endsWith("06") ? "campus-mm-0.6" : "campus-mm-0.5";
            for (String mode : new String[]{"cli", "persistent"}) {
                try (var context = RouteHttpTest.start(RouteHttpTest.dependency("WUT_PLANNER_EXE"), graph, null, mode)) {
                    RouteHttpTest.awaitReady(context);
                    var legacy = RouteHttpTest.send(context, "{\"origin\":\"鉴湖主楼\",\"destination\":\"博学主楼\"}");
                    assertEquals(200, legacy.statusCode(), legacy.body());
                    assertEquals(version, legacy.headers().firstValue("X-Graph-Version").orElseThrow());
                    var now = PlannerPersistentHttpTest.manualQuery(context, query("depart_now", null));
                    assertEquals(200, now.statusCode(), now.body());
                    var nowJson = JSON.readTree(now.body());
                    assertEquals("OK", nowJson.path("status").stringValue());
                    assertEquals(1, nowJson.path("journeys").valueStream().filter(j -> j.path("is_best").booleanValue()).count());
                    for (var candidate : nowJson.path("journeys")) {
                        assertEquals("unknown", candidate.at("/on_time/level").stringValue());
                        assertTrue(candidate.at("/on_time/probability").isNull());
                    }
                    var deadline = OffsetDateTime.now(ZoneOffset.ofHours(8)).plusDays(1).withHour(8).withMinute(0).withSecond(49).withNano(123);
                    var arrive = PlannerPersistentHttpTest.manualQuery(context, query("arrive_by", deadline));
                    assertEquals(200, arrive.statusCode(), arrive.body());
                    var planned = JSON.readTree(arrive.body());
                    assertEquals("OK", planned.path("status").stringValue());
                    assertFalse(planned.path("journeys").isEmpty());
                    assertEquals(1, planned.path("journeys").valueStream().filter(j -> j.path("is_best").booleanValue()).count());
                    for (var candidate : planned.path("journeys")) {
                        assertEquals(deadline.withSecond(0).withNano(0), OffsetDateTime.parse(candidate.at("/on_time/deadline").stringValue()));
                        if (candidate.path("is_best").booleanValue()) assertEquals(planned.path("best_journey_id"), candidate.path("journey_id"));
                    }
                    var missed = PlannerPersistentHttpTest.manualQuery(context, query("arrive_by", OffsetDateTime.now(ZoneOffset.ofHours(8)).plusMinutes(2)));
                    assertEquals(200, missed.statusCode(), missed.body());
                    var infeasible = JSON.readTree(missed.body());
                    assertEquals("NO_ROUTE", infeasible.path("status").stringValue());
                    assertEquals("DEADLINE_INFEASIBLE", infeasible.at("/error/code").stringValue());
                    assertTrue(infeasible.path("best_journey_id").isNull());
                    assertTrue(infeasible.path("journeys").isEmpty());
                    assertTrue(infeasible.path("fastest_partial").isObject());
                    assertFalse(infeasible.at("/fastest_partial/is_best").booleanValue());
                    System.out.println("05 real protocol acceptance graph=" + version + " mode=" + mode + " branches=OK,DEADLINE_INFEASIBLE fastest=present");
                }
            }
        }
    }
    @Test void realNoEdgeUsesTheLegalCompactExceptionInBothExecutionModesAndEntrances() throws Exception {
        for (String graphKey : new String[]{"WUT_PLANNER_GRAPH", "WUT_PLANNER_GRAPH_06"}) {
            var graph = (ObjectNode) JSON.readTree(Files.readAllBytes(Path.of(RouteHttpTest.dependency(graphKey))));
            for (String field : new String[]{"walk_edges", "bus_rides"}) {
                var edges = JSON.createArrayNode();
                for (var edge : graph.path(field)) if (!"jh_aite".equals(edge.path("from").asString()) && !"jh_aite".equals(edge.path("to").asString())) edges.add(edge);
                graph.set(field, edges);
            }
            Path isolated = Files.write(temporary.resolve(graphKey + ".json"), JSON.writeValueAsBytes(graph));
            for (String mode : new String[]{"cli", "persistent"}) {
                try (var context = RouteHttpTest.start(RouteHttpTest.dependency("WUT_PLANNER_EXE"), isolated.toString(), null, mode)) {
                    RouteHttpTest.awaitReady(context);
                    var legacy = RouteHttpTest.send(context, "{\"origin\":\"鉴湖主楼\",\"destination\":\"博学主楼\"}");
                    assertEquals(200, legacy.statusCode(), legacy.body());
                    assertEquals("NO_ROUTE", JSON.readTree(legacy.body()).path("status").stringValue());
                    var manual = PlannerPersistentHttpTest.manualQuery(context, query("depart_now", null));
                    assertEquals(200, manual.statusCode(), manual.body());
                    assertEquals("NO_EDGE", JSON.readTree(manual.body()).at("/error/code").stringValue());
                    assertTrue(JSON.readTree(manual.body()).path("journeys").isEmpty());
                    System.out.println("05 real no-edge acceptance graph=" + graph.path("version").asString() + " mode=" + mode + " both-entrances=NO_ROUTE");
                }
            }
        }
    }
}
