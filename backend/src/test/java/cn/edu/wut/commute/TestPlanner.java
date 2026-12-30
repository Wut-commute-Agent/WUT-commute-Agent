package cn.edu.wut.commute;

import java.nio.file.Path;
import cn.edu.wut.commute.catalog.PlaceCatalog;
import cn.edu.wut.commute.planner.PlannerResultValidator;
import cn.edu.wut.commute.planner.ExecutionChecks;
import cn.edu.wut.commute.planner.execution.PlannerCli;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** Test composition edge for the transport seam; no production shortcut constructors. */
final class TestPlanner {
    private final PlannerCli<JsonNode> transport;
    TestPlanner(Path executable, Path graph) throws Exception {
        var catalog = new PlaceCatalog(graph);
        var validator = new PlannerResultValidator(catalog.snapshot().graphVersion());
        transport = new PlannerCli<>(executable, graph, false, catalog::available, new ExecutionChecks<JsonNode>() {
            public void ready(JsonNode envelope) throws java.io.IOException { validator.ready(envelope); }
            public JsonNode result(JsonNode response, JsonNode request) throws java.io.IOException {
                validator.result(response, request);
                return response; // Existing transport tests inspect the validated wire envelope.
            }
        });
    }
    boolean available() { return transport.available(); }
    JsonNode run(byte[] input) throws Exception { return transport.run(input); }
    JsonNode departNow(String origin, String destination) throws Exception {
        var json = JsonMapper.builder().build();
        var request = json.createObjectNode();
        request.putObject("origin").put("node_id", origin);
        request.putObject("destination").put("node_id", destination);
        request.putObject("time").put("mode", "depart_now").putNull("value");
        return run(json.writeValueAsBytes(request));
    }
}
