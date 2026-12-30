package cn.edu.wut.commute.planner;

import java.io.IOException;

import org.junit.jupiter.api.Test;
import tools.jackson.databind.json.JsonMapper;

import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertThrows;

/** Public process-boundary checks for NO_EDGE and fastest_partial. */
class PlannerResultValidatorTest {
    private static final JsonMapper JSON = JsonMapper.builder().build();

    private static tools.jackson.databind.JsonNode node(String json) throws Exception {
        return JSON.readTree(json);
    }

    private static final String WALK_JOURNEY = """
            {"journey_id":"j-001","label":"fastest","is_best":false,
             "summary":{"total_minutes":10,"depart_at":"2026-12-27T08:00:00+08:00","arrive_at":"2026-12-27T08:10:00+08:00"},
             "legs":[{"mode":"walk","from":{"node_id":"jh_aite","name":"爱特楼"},"to":{"node_id":"nh_bohu_zhu","name":"博学主楼"},
                      "start_at":"2026-12-27T08:00:00+08:00","end_at":"2026-12-27T08:10:00+08:00","minutes":10}]}""";

    private static final String ARRIVE_BY = """
            {"origin":{"node_id":"jh_aite"},"destination":{"node_id":"nh_bohu_zhu"},"time":{"mode":"arrive_by","value":"2026-12-27T08:00:00+08:00"}}""";
    private static final String DEPART_NOW = """
            {"origin":{"node_id":"jh_aite"},"destination":{"node_id":"nh_bohu_zhu"},"time":{"mode":"depart_now","value":null}}""";

    private static String noRoute(String code, String extraFields) {
        return "{\"schema_version\":\"0.2\",\"status\":\"NO_ROUTE\",\"error\":{\"code\":\"" + code + "\",\"message\":\"x\"}"
                + (extraFields.isEmpty() ? "" : "," + extraFields) + "}";
    }

    @Test
    void noEdgeWithEmptyJourneysAndNoBestPasses() throws Exception {
        assertDoesNotThrow(() -> new PlannerResultValidator("campus-mm-0.5").result(
                node(noRoute("NO_EDGE", "\"best_journey_id\":null,\"journeys\":[]")),
                node(DEPART_NOW)));
    }

    @Test
    void noEdgeWithBestJourneyOrJourneysIsRejected() throws Exception {
        assertThrows(IOException.class, () -> new PlannerResultValidator("campus-mm-0.5").result(
                node(noRoute("NO_EDGE", "\"best_journey_id\":\"j-001\",\"journeys\":[]")), node(DEPART_NOW)));
        assertThrows(IOException.class, () -> new PlannerResultValidator("campus-mm-0.5").result(
                node(noRoute("NO_EDGE", "\"best_journey_id\":null,\"journeys\":[{\"journey_id\":\"j-001\"}]")), node(DEPART_NOW)));
    }

    @Test
    void fastestPartialIsOnlyAllowedForDeadlineInfeasible() throws Exception {
        assertThrows(IOException.class, () -> new PlannerResultValidator("campus-mm-0.5").result(
                node(noRoute("NO_EDGE", "\"fastest_partial\":" + WALK_JOURNEY)), node(DEPART_NOW)));
        assertThrows(IOException.class, () -> new PlannerResultValidator("campus-mm-0.5").result(
                node("{\"schema_version\":\"0.2\",\"status\":\"OK\",\"data_freshness\":{\"graph_version\":\"campus-mm-0.5\"},"
                        + "\"best_journey_id\":\"j-001\",\"journeys\":[" + WALK_JOURNEY + "],\"fastest_partial\":" + WALK_JOURNEY + "}"),
                node(DEPART_NOW)));
    }

    @Test
    void deadlineInfeasibleOnlyValidForArriveBy() throws Exception {
        assertThrows(IOException.class, () -> new PlannerResultValidator("campus-mm-0.5").result(
                node(noRoute("DEADLINE_INFEASIBLE", "\"best_journey_id\":null,\"journeys\":[]")), node(DEPART_NOW)));
        assertDoesNotThrow(() -> new PlannerResultValidator("campus-mm-0.5").result(
                node(noRoute("DEADLINE_INFEASIBLE", "\"best_journey_id\":null,\"journeys\":[]")), node(ARRIVE_BY)));
    }

    @Test
    void deadlineInfeasibleWithValidFastestPartialPasses() throws Exception {
        assertDoesNotThrow(() -> new PlannerResultValidator("campus-mm-0.5").result(
                node(noRoute("DEADLINE_INFEASIBLE",
                        "\"best_journey_id\":null,\"journeys\":[],\"fastest_partial\":" + WALK_JOURNEY)),
                node(ARRIVE_BY)));
    }

    @Test
    void deadlineInfeasibleWithMalformedFastestPartialIsRejected() throws Exception {
        String broken = WALK_JOURNEY.replace("\"end_at\":\"2026-12-27T08:10:00+08:00\"",
                "\"end_at\":\"2026-12-27T08:11:00+08:00\"");
        assertThrows(IOException.class, () -> new PlannerResultValidator("campus-mm-0.5").result(
                node(noRoute("DEADLINE_INFEASIBLE", "\"best_journey_id\":null,\"journeys\":[],\"fastest_partial\":" + broken)),
                node(ARRIVE_BY)));
    }

    @Test
    void wrongGraphFreshnessIsUnavailableRatherThanNoRoute() throws Exception {
        assertThrows(PlannerTransport.UnavailableException.class, () -> new PlannerResultValidator("campus-mm-0.5").result(
                node("{\"schema_version\":\"0.2\",\"status\":\"NO_ROUTE\",\"error\":{\"code\":\"NO_EDGE\",\"message\":\"x\"},"
                        + "\"data_freshness\":{\"graph_version\":\"other\"},\"best_journey_id\":null,\"journeys\":[]}"),
                node(DEPART_NOW)));
    }
}
