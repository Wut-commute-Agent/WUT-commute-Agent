package cn.edu.wut.commute;

import java.nio.file.*;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import tools.jackson.databind.json.JsonMapper;
import static org.junit.jupiter.api.Assertions.*;

class MapSnapshotHttpTest {
    private static final JsonMapper JSON = JsonMapper.builder().build();
    @TempDir Path temp;
    private static String query(String from, String to, boolean arrival) {
        return "{\"originId\":\"" + from + "\",\"destinationId\":\"" + to + "\",\"timeMode\":\"" + (arrival ? "arrive_by" : "depart_now") + "\",\"timeValue\":" + (arrival ? "\"" + OffsetDateTime.now(ZoneOffset.ofHours(8)).plusHours(12).withSecond(0).withNano(0) + "\"" : "null") + "}";
    }
    @Test void explicitWrongHandshakeOrResultVersionQuarantinesWorkerButNotCatalog() throws Exception {
        for (boolean wrongHandshake : new boolean[]{true, false}) {
            Path executable = temp.resolve("wrong-" + wrongHandshake);
            String handshake = "{\"ready\":true,\"schema_version\":\"0.2\",\"graph_version\":\"" + (wrongHandshake ? "campus-mm-0.5" : "campus-mm-0.6") + "\"}";
            // Exactly one boundary is wrong: result validation must not mask a missed handshake.
            String resultVersion = wrongHandshake ? "campus-mm-0.6" : "campus-mm-0.5";
            String response = "{\"schema_version\":\"0.2\",\"status\":\"NO_ROUTE\",\"error\":{\"code\":\"NO_EDGE\"},\"data_freshness\":{\"graph_version\":\"" + resultVersion + "\"}}";
            Files.writeString(executable, "#!/bin/sh\nprintf '%s\\n' '" + handshake + "'\nwhile read -r line; do printf '%s\\n' '" + response + "'; done\n");
            assertTrue(executable.toFile().setExecutable(true));
            try (var context = RouteHttpTest.startPersistent(executable.toString(), RouteHttpTest.dependency("WUT_PLANNER_GRAPH_06"))) {
                if (wrongHandshake) RouteHttpTest.awaitStartupFailure(context);
                else RouteHttpTest.awaitReady(context);
                assertEquals(503, ManualQueryHttpTest.request(context, "/api/v1/route-queries", query("jh_aite", "jh_dorm_beiyuan", false)).statusCode());
                assertEquals(200, ManualQueryHttpTest.request(context, "/api/v1/places", null).statusCode());
                Path restored = Files.copy(Path.of(RouteHttpTest.dependency("WUT_PLANNER_EXE")), temp.resolve("restored-" + wrongHandshake));
                assertTrue(restored.toFile().setExecutable(true));
                Files.move(restored, executable, StandardCopyOption.REPLACE_EXISTING);
                RouteHttpTest.awaitReady(context);
                assertEquals(200, ManualQueryHttpTest.request(context, "/api/v1/route-queries", query("jh_aite", "jh_dorm_beiyuan", false)).statusCode());
            }
        }
    }
    @Test void catalogSurvivesMissingProgramAndRestoredProgramPlansWithoutRestart() throws Exception {
        Path executable = temp.resolve("planner");
        String graph = RouteHttpTest.dependency("WUT_PLANNER_GRAPH_06");
        try (var context = RouteHttpTest.startPersistent(executable.toString(), graph)) {
            RouteHttpTest.awaitStartupFailure(context);
            assertEquals(200, ManualQueryHttpTest.request(context, "/api/v1/places", null).statusCode());
            assertEquals(503, ManualQueryHttpTest.request(context, "/api/v1/route-queries", query("jh_aite", "jh_dorm_beiyuan", false)).statusCode());
            Files.copy(Path.of(RouteHttpTest.dependency("WUT_PLANNER_EXE")), executable);
            assertTrue(executable.toFile().setExecutable(true));
            RouteHttpTest.awaitReady(context);
            assertEquals(200, ManualQueryHttpTest.request(context, "/api/v1/route-queries", query("jh_aite", "jh_dorm_beiyuan", false)).statusCode());
        }
    }
    @Test void removedLegacyLocationAndRenamedAddedPlaceDoNotDisableOtherRealQueries() throws Exception {
        var graph = (tools.jackson.databind.node.ObjectNode) JSON.readTree(Files.readString(Path.of(RouteHttpTest.dependency("WUT_PLANNER_GRAPH_06"))));
        var nodes = JSON.createArrayNode();
        for (var node : graph.path("nodes")) {
            if ("nh_bohu_zhu".equals(node.path("id").asString())) continue;
            if ("jh_dorm_beiyuan".equals(node.path("id").asString())) {
                ((tools.jackson.databind.node.ObjectNode) node).put("name", "隔离改名").put("short_name", "隔离改名");
            }
            nodes.add(node);
        }
        graph.set("nodes", nodes);
        for (String field : new String[]{"walk_edges", "bus_rides"}) {
            var edges = JSON.createArrayNode();
            for (var edge : graph.path(field)) if (!"nh_bohu_zhu".equals(edge.path("from").asString()) && !"nh_bohu_zhu".equals(edge.path("to").asString())) edges.add(edge);
            graph.set(field, edges);
        }
        Path isolated = Files.writeString(temp.resolve("isolated.json"), JSON.writeValueAsString(graph));
        try (var context = RouteHttpTest.startPersistent(RouteHttpTest.dependency("WUT_PLANNER_EXE"), isolated.toString())) {
            RouteHttpTest.awaitReady(context);
            var directory = ManualQueryHttpTest.request(context, "/api/v1/places", null);
            assertEquals(200, directory.statusCode());
            assertTrue(directory.body().contains("隔离改名"));
            assertFalse(directory.body().contains("nh_bohu_zhu"));
            var result = ManualQueryHttpTest.request(context, "/api/v1/route-queries", query("jh_aite", "jh_dorm_beiyuan", false));
            assertEquals(200, result.statusCode(), result.body());
            assertEquals("OK", JSON.readTree(result.body()).path("status").asString());
            assertEquals(400, RouteHttpTest.send(context, "{\"origin\":\"鉴湖主楼\",\"destination\":\"博学主楼\"}").statusCode());
            // Readiness is no longer coupled to the removed legacy destination.
            assertEquals(200, RouteHttpTest.send(context, null).statusCode());
        }
    }
    @Test void replacingSameVersionAfterDispatchInvalidatesTheInFlightResult() throws Exception {
        Path selected = Files.copy(Path.of(RouteHttpTest.dependency("WUT_PLANNER_GRAPH")), temp.resolve("selected.json"));
        Path replacement = Files.copy(selected, temp.resolve("selected.json.next"));
        // The worker receives --serve <graph>. Replace only after reading the dispatched request,
        // before returning an otherwise valid NO_EDGE. No timing assumptions or sleeps.
        Path worker = Files.writeString(temp.resolve("replace-during-query"), """
                #!/bin/sh
                set -eu
                echo '{"ready":true,"schema_version":"0.2","graph_version":"campus-mm-0.5"}'
                read -r request
                mv "$2.next" "$2"
                echo '{"schema_version":"0.2","status":"NO_ROUTE","error":{"code":"NO_EDGE"}}'
                cat >/dev/null
                """);
        assertTrue(worker.toFile().setExecutable(true));
        try (var context = RouteHttpTest.startPersistent(worker.toString(), selected.toString())) {
            RouteHttpTest.awaitReady(context);
            var response = ManualQueryHttpTest.request(context, "/api/v1/route-queries", query("jh_aite", "jh_xuehai", false));
            assertFalse(Files.exists(replacement));
            assertEquals(503, response.statusCode());
            assertEquals("PLANNER_UNAVAILABLE", JSON.readTree(response.body()).path("code").asString());
            assertEquals(503, ManualQueryHttpTest.request(context, "/api/v1/places", null).statusCode());
        }
    }

    @Test void invalidCandidateNeverFallsBackImplicitlyAndRuntimeReplacementRequiresExplicitRestart() throws Exception {
        String exe = RouteHttpTest.dependency("WUT_PLANNER_EXE");
        Path previous = Path.of(RouteHttpTest.dependency("WUT_PLANNER_GRAPH"));
        Path selected = Files.copy(previous, temp.resolve("selected.json"));
        Path bad = Files.writeString(temp.resolve("bad.json"), "{\"version\":\"campus-mm-0.5\",\"nodes\":[]}");
        try (var active = RouteHttpTest.startPersistent(exe, selected.toString()); var candidate = RouteHttpTest.startPersistent(exe, bad.toString())) {
            RouteHttpTest.awaitReady(active);
            assertEquals(503, ManualQueryHttpTest.request(candidate, "/api/v1/places", null).statusCode());
            assertEquals(200, ManualQueryHttpTest.request(active, "/api/v1/places", null).statusCode());
            assertEquals(200, ManualQueryHttpTest.request(active, "/api/v1/route-queries", query("jh_aite", "jh_xuehai", false)).statusCode());
            Path replacement = Files.copy(previous, temp.resolve("replacement.json"));
            Files.move(replacement, selected, StandardCopyOption.REPLACE_EXISTING);
            assertEquals(503, ManualQueryHttpTest.request(active, "/api/v1/places", null).statusCode());
            assertEquals(503, ManualQueryHttpTest.request(active, "/api/v1/route-queries", query("jh_aite", "jh_xuehai", false)).statusCode());
        }
        try (var fallback = RouteHttpTest.startPersistent(exe, previous.toString())) {
            RouteHttpTest.awaitReady(fallback);
            assertEquals(200, ManualQueryHttpTest.request(fallback, "/api/v1/route-queries", query("jh_aite", "jh_xuehai", false)).statusCode());
            assertEquals("campus-mm-0.5", JSON.readTree(ManualQueryHttpTest.request(fallback, "/api/v1/places", null).body()).path("graphVersion").asString());
        }
    }
    @Test void sameApplicationSwitchesRealGraphsForwardAndBackWithBothTimeModesAndNewPlace() throws Exception {
        String exe = RouteHttpTest.dependency("WUT_PLANNER_EXE");
        String oldGraph = RouteHttpTest.dependency("WUT_PLANNER_GRAPH");
        String newGraph = RouteHttpTest.dependency("WUT_PLANNER_GRAPH_06");
        for (String graph : new String[]{oldGraph, newGraph, oldGraph}) {
            boolean newer = graph.equals(newGraph);
            String version = newer ? "campus-mm-0.6" : "campus-mm-0.5";
            try (var context = RouteHttpTest.startPersistent(exe, graph)) {
                RouteHttpTest.awaitReady(context);
                var directory = ManualQueryHttpTest.request(context, "/api/v1/places", null);
                assertEquals(200, directory.statusCode());
                var places = JSON.readTree(directory.body());
                assertEquals(version, places.path("graphVersion").asString());
                assertEquals(newer ? 106 : 78, places.path("places").size());
                for (boolean arrival : new boolean[]{false, true}) {
                    var response = ManualQueryHttpTest.request(context, "/api/v1/route-queries", query("jh_aite", newer ? "jh_dorm_beiyuan" : "jh_xuehai", arrival));
                    assertEquals(200, response.statusCode(), response.body());
                    assertEquals(version, response.headers().firstValue("X-Graph-Version").orElse(""));
                    var body = JSON.readTree(response.body());
                    assertEquals("OK", body.path("status").asString(), response.body());
                    assertEquals(version, body.path("graphVersion").asString());
                    assertFalse(body.path("journeys").isEmpty());
                }
                assertEquals(version, JSON.readTree(RouteHttpTest.send(context, null).body()).path("graphVersion").asString());
            }
        }
    }
}
