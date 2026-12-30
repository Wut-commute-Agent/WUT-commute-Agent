package cn.edu.wut.commute.planner;

import java.io.IOException;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.json.JsonMapper;
import static org.junit.jupiter.api.Assertions.*;

class MapSnapshotProtocolTest {
    private static final JsonMapper JSON = JsonMapper.builder().build();
    @Test void readyRequiresActualStringVersionsAndAnActualTrueBoolean() throws Exception {
        var validator = new PlannerResultValidator("42");
        assertDoesNotThrow(() -> validator.ready(JSON.readTree("{\"ready\":true,\"schema_version\":\"0.2\",\"graph_version\":\"42\"}")));
        for (String envelope : new String[]{
                "{\"ready\":true,\"schema_version\":\"0.2\",\"graph_version\":42}",
                "{\"ready\":true,\"schema_version\":0.2,\"graph_version\":\"42\"}",
                "{\"ready\":\"true\",\"schema_version\":\"0.2\",\"graph_version\":\"42\"}",
                "{\"ready\":1,\"schema_version\":\"0.2\",\"graph_version\":\"42\"}",
                "{\"ready\":false,\"schema_version\":\"0.2\",\"graph_version\":\"42\"}",
                "{\"ready\":null,\"schema_version\":\"0.2\",\"graph_version\":\"42\"}"}) {
            assertThrows(PlannerTransport.UnavailableException.class, () -> validator.ready(JSON.readTree(envelope)), envelope);
        }
    }
    @Test void selectedVersionIsRequiredForHandshakeAndExplicitResultVersionButNoEdgeMayOmitIt() throws Exception {
        var validator = new PlannerResultValidator("isolated-v2");
        assertDoesNotThrow(() -> validator.ready(JSON.readTree("{\"ready\":true,\"schema_version\":\"0.2\",\"graph_version\":\"isolated-v2\"}")));
        assertThrows(PlannerTransport.UnavailableException.class, () -> validator.ready(JSON.readTree("{\"ready\":true,\"schema_version\":\"0.2\",\"graph_version\":\"campus-mm-0.5\"}")));
        var request = JSON.readTree("{\"origin\":{\"node_id\":\"a\"},\"destination\":{\"node_id\":\"b\"},\"time\":{\"mode\":\"depart_now\"}}");
        String noRoute = "{\"schema_version\":\"0.2\",\"status\":\"NO_ROUTE\",\"error\":{\"code\":\"NO_EDGE\"}";
        assertDoesNotThrow(() -> validator.result(JSON.readTree(noRoute + "}"), request));
        assertDoesNotThrow(() -> validator.result(JSON.readTree(noRoute + ",\"data_freshness\":{\"graph_version\":\"isolated-v2\"}}"), request));
        assertThrows(PlannerTransport.UnavailableException.class, () -> validator.result(JSON.readTree(noRoute + ",\"data_freshness\":{\"graph_version\":\"campus-mm-0.5\"}}"), request));
    }
}
