package cn.edu.wut.commute.planner;

import java.io.IOException;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
import static org.junit.jupiter.api.Assertions.*;

/** Public protocol check seam; literals are independent v0.2 minute examples. */
class PlannerProtocolBehaviorTest {
    private static final JsonMapper JSON = JsonMapper.builder().build();
    private static final String ARRIVAL = """
            {"origin":{"node_id":"a"},"destination":{"node_id":"b"},
             "time":{"mode":"arrive_by","value":"2026-12-29T08:30:49+08:00"}}""";
    private static final String RESPONSE = """
            {"schema_version":"0.2","status":"OK","data_freshness":{"graph_version":"test"},
             "request_echo":{"origin":{"node_id":"a"},"destination":{"node_id":"b"},"time_mode":"arrive_by","deadline":"2026-12-29T08:30:00+08:00"},
             "best_journey_id":"j1","journeys":[{"journey_id":"j1",
             "summary":{"depart_at":"2026-12-29T08:00:00+08:00","arrive_at":"2026-12-29T08:10:00+08:00","total_minutes":10},
             "legs":[{"mode":"walk","from":{"node_id":"a","name":"A"},"to":{"node_id":"b","name":"B"},
             "start_at":"2026-12-29T08:00:00+08:00","end_at":"2026-12-29T08:10:00+08:00","minutes":10}]}]}""";
    private static JsonNode node(String value) throws Exception { return JSON.readTree(value); }
    private static void accept(String response, String request) throws Exception {
        new PlannerResultValidator("test").result(node(response), node(request));
    }
    @Test void sameEndpointsCannotHideAnotherDeadlineMinute() throws Exception {
        assertDoesNotThrow(() -> accept(RESPONSE, ARRIVAL));
        assertThrows(IOException.class, () -> accept(RESPONSE.replace("08:30:00", "08:31:00"), ARRIVAL));
    }
    @Test void compactRecommendationStillMustMeetTheRequestedMinute() {
        String exact = RESPONSE.replace("08:00:00", "08:20:00").replace("08:10:00", "08:30:00");
        String late = RESPONSE.replace("08:00:00", "08:21:00").replace("08:10:00", "08:31:00");
        assertDoesNotThrow(() -> accept(exact, ARRIVAL));
        assertThrows(IOException.class, () -> accept(late, ARRIVAL));
    }
    @Test void suppliedWeatherAndKnownLabelsCannotContradictTheRequestOrRole() {
        String recommended = RESPONSE.replace("\"summary\":", "\"label\":\"recommended\",\"summary\":");
        String clear = recommended.replace("\"status\":", "\"weather\":{\"provided\":false},\"status\":");
        assertDoesNotThrow(() -> accept(clear, ARRIVAL));
        assertAll(
                () -> assertThrows(IOException.class, () -> accept(clear.replace("false", "true"), ARRIVAL)),
                () -> assertThrows(IOException.class, () -> accept(clear.replace("false", "\"false\""), ARRIVAL)),
                () -> assertThrows(IOException.class, () -> accept(clear.replace("recommended", "fastest"), ARRIVAL)),
                () -> assertThrows(IOException.class, () -> accept(clear.replace("recommended", "alternative"), ARRIVAL)));
    }
    @Test void everyProvidedTimingAndRecommendationMustAgree() throws Exception {
        String timing = "\"on_time\":{\"level\":\"safe\",\"probability\":0.95,\"deadline\":\"2026-12-29T08:30:00+08:00\",\"latest_depart_at\":\"2026-12-29T08:00:00+08:00\"},";
        String detailed = RESPONSE.replace("\"summary\":", timing + "\"summary\":");
        assertDoesNotThrow(() -> accept(detailed, ARRIVAL));
        for (String broken : new String[]{
                detailed.replace("\"deadline\":\"2026-12-29T08:30:00+08:00\",\"latest", "\"deadline\":\"2026-12-29T08:31:00+08:00\",\"latest"),
                detailed.replace("\"latest_depart_at\":\"2026-12-29T08:00:00+08:00\"", "\"latest_depart_at\":\"2026-12-29T08:31:00+08:00\""),
                detailed.replace("\"level\":\"safe\"", "\"level\":\"late\""),
                RESPONSE.replace("\"journey_id\":\"j1\"", "\"journey_id\":\"j1\",\"is_best\":false"),
                RESPONSE.replace("+08:00", "+09:00"),
                RESPONSE.replace("\"time_mode\":\"arrive_by\"", "\"time_mode\":\"depart_now\""),
                RESPONSE.replace("\"node_id\":\"a\"", "\"node_id\":\"wrong\""),
                RESPONSE.replace("\"schema_version\":\"0.2\"", "\"schema_version\":\"0.3\""),
                RESPONSE.replace("\"status\":\"OK\"", "\"status\":\"UNKNOWN\""),
                RESPONSE.replace("\"best_journey_id\":\"j1\"", "\"best_journey_id\":\"absent\""),
                RESPONSE.replace("\"end_at\":\"2026-12-29T08:10:00+08:00\"", "\"end_at\":\"2026-12-29T08:11:00+08:00\""),
                RESPONSE.replace("\"name\":\"A\"", "\"name\":\"A\",\"lon\":181,\"lat\":30")}) {
            assertThrows(IOException.class, () -> accept(broken, ARRIVAL), broken);
        }
    }
    @Test void malformedTimestampsAreProtocolFailuresAndOptionalDetailsStayOptional() throws Exception {
        assertThrows(IOException.class, () -> accept(RESPONSE.replace("2026-12-29T08:00:00+08:00", "not-a-time"), ARRIVAL));
        assertThrows(IOException.class, () -> accept(RESPONSE.replace("08:00:00", "08:00:01"), ARRIVAL));
        var compact = new PlannerResultValidator("test").result(node(RESPONSE.replace("\"summary\":", "\"optional_future\":true,\"title\":\"Walk\",\"summary\":")), node(ARRIVAL));
        var journey = ((cn.edu.wut.commute.query.PlanningResult.Planned) compact).journeys().get(0);
        assertEquals("Walk", journey.title());
        assertNull(journey.summary().costCny());
        assertNull(journey.weatherAdjustment());
        assertTrue(journey.legs().get(0).geometry().isEmpty());
    }
    @Test void noWeatherInputCannotBeEchoedOrDisplayedAsObservedWeather() throws Exception {
        String honest = RESPONSE.replace("\"time_mode\":", "\"weather_used\":false,\"time_mode\":")
                .replace("\"summary\":", "\"weather_adjustment\":{\"applied\":false,\"walk_speed_factor\":1.0,\"bus_ride_delay_minutes\":0},\"summary\":");
        assertDoesNotThrow(() -> accept(honest, ARRIVAL));
        for (String broken : new String[]{honest.replace("\"weather_used\":false", "\"weather_used\":true"),
                honest.replace("\"applied\":false", "\"applied\":true"),
                honest.replace("\"walk_speed_factor\":1.0", "\"walk_speed_factor\":0.85"),
                honest.replace("\"bus_ride_delay_minutes\":0", "\"bus_ride_delay_minutes\":3")}) {
            assertThrows(IOException.class, () -> accept(broken, ARRIVAL));
        }
    }
    @Test void suppliedPunctualityLevelMustAgreeWithItsReportedProbability() throws Exception {
        String timing = "\"on_time\":{\"level\":\"safe\",\"probability\":0.95,\"deadline\":\"2026-12-29T08:30:00+08:00\"},";
        String detailed = RESPONSE.replace("\"summary\":", timing + "\"summary\":");
        for (String broken : new String[]{
                detailed.replace("\"probability\":0.95", "\"probability\":0.1"),
                detailed.replace("\"probability\":0.95", "\"probability\":null"),
                detailed.replace("\"level\":\"safe\"", "\"level\":\"tight\"")}) {
            assertThrows(IOException.class, () -> accept(broken, ARRIVAL));
        }
        assertDoesNotThrow(() -> accept(detailed.replace("\"level\":\"safe\"", "\"level\":\"tight\"").replace("0.95", "0.5"), ARRIVAL));
        assertDoesNotThrow(() -> accept(detailed.replace("0.95", "0.9"), ARRIVAL));
    }
    @Test void optionalModeAndSummaryDetailsCannotContradictTheActualLegs() throws Exception {
        assertDoesNotThrow(() -> accept(RESPONSE.replace("\"summary\":", "\"modes\":[\"walk\"],\"summary\":"), ARRIVAL));
        for (String broken : new String[]{
                RESPONSE.replace("\"summary\":", "\"modes\":[\"campus_bus\"],\"summary\":"),
                RESPONSE.replace("\"total_minutes\":10", "\"boardings\":1,\"total_minutes\":10"),
                RESPONSE.replace("\"total_minutes\":10", "\"transfers\":1,\"total_minutes\":10"),
                RESPONSE.replace("\"total_minutes\":10", "\"walk_minutes\":9,\"total_minutes\":10"),
                RESPONSE.replace("\"mode\":\"walk\"", "\"mode\":\"wait\"")}) {
            assertThrows(IOException.class, () -> accept(broken, ARRIVAL));
        }
    }
    @Test void legacyNoRouteMayOmitVersionAndEchoButNeverIgnoreExplicitContradictions() throws Exception {
        String noRoute = "{\"status\":\"NO_ROUTE\",\"error\":{\"code\":\"NO_EDGE\"}}";
        assertDoesNotThrow(() -> accept(noRoute, ARRIVAL));
        assertDoesNotThrow(() -> accept(noRoute.replace("\"status\":", "\"data_freshness\":{},\"status\":"), ARRIVAL));
        assertThrows(IOException.class, () -> accept(noRoute.replace("\"status\":", "\"schema_version\":\"0.1\",\"status\":"), ARRIVAL));
        assertThrows(PlannerTransport.UnavailableException.class, () -> accept(noRoute.replace("\"status\":", "\"data_freshness\":{\"graph_version\":\"other\"},\"status\":"), ARRIVAL));
        String missed = noRoute.replace("NO_EDGE", "DEADLINE_INFEASIBLE");
        var candidate = ((tools.jackson.databind.node.ObjectNode) node(RESPONSE).path("journeys").get(0)).deepCopy();
        candidate.putObject("on_time").put("level", "safe").put("probability", 0.95).put("deadline", "2026-12-29T08:30:00+08:00");
        var contradictory = (tools.jackson.databind.node.ObjectNode) node(missed);
        contradictory.set("fastest_partial", candidate);
        assertThrows(IOException.class, () -> accept(contradictory.toString(), ARRIVAL));
        assertInstanceOf(cn.edu.wut.commute.query.PlanningResult.DeadlineInfeasible.class,
                new PlannerResultValidator("test").result(node(missed), node(ARRIVAL)));
    }
    @Test void untrustedWarningsCannotPublishPathsCommandsOrPersonalDiagnostics() throws Exception {
        var result = new PlannerResultValidator("test").result(node(RESPONSE.replace("\"journeys\":", "\"warnings\":[\"结果不含实时数据（无实时到站/路况）\",\"/home/private/person-trip token=secret command=planner\"],\"journeys\":")), node(ARRIVAL));
        assertTrue(result.warnings().contains("结果不含实时数据（无实时到站/路况）"));
        assertTrue(result.warnings().stream().anyMatch(w -> w.contains("天气")));
        assertFalse(result.warnings().toString().contains("private"));
        assertFalse(result.warnings().toString().contains("secret"));
    }
    @Test void departureWithoutDeadlineCannotClaimPunctuality() throws Exception {
        String departure = ARRIVAL.replace("arrive_by", "depart_now").replace("\"2026-12-29T08:30:49+08:00\"", "null");
        String response = RESPONSE.replace("arrive_by", "depart_now").replace("\"2026-12-29T08:30:00+08:00\"", "null");
        assertDoesNotThrow(() -> accept(response, departure));
        assertThrows(IOException.class, () -> accept(response.replace("\"summary\":", "\"on_time\":{\"level\":\"safe\",\"probability\":0.95},\"summary\":"), departure));
    }
}
