package cn.edu.wut.commute.planner;

import java.io.IOException;
import cn.edu.wut.commute.query.PlanningResult;
import tools.jackson.databind.JsonNode;

/** Consumer-owned protocol checks, completed inside the execution lock before worker reuse. */
public final class PlannerResultValidator implements ExecutionChecks<PlanningResult> {
    private final PlannerProtocol protocol;
    private final String graphVersion;
    public PlannerResultValidator(String graphVersion) {
        if (graphVersion == null || graphVersion.isBlank()) throw new IllegalArgumentException("Missing graph version");
        this.graphVersion = graphVersion;
        this.protocol = new PlannerProtocol(graphVersion);
    }

    public void ready(JsonNode envelope) throws IOException {
        if (envelope == null || !envelope.path("ready").isBoolean() || !envelope.path("ready").booleanValue()
                || !envelope.path("schema_version").isString() || !"0.2".equals(envelope.path("schema_version").stringValue())
                || !envelope.path("graph_version").isString() || !graphVersion.equals(envelope.path("graph_version").stringValue())) {
            throw new PlannerTransport.UnavailableException();
        }
    }

    public PlanningResult result(JsonNode response, JsonNode request) throws IOException {
        return protocol.result(response, request);
    }
}
