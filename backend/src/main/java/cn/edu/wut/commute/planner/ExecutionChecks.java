package cn.edu.wut.commute.planner;

import java.io.IOException;
import tools.jackson.databind.JsonNode;

/** Protocol-owned checks invoked inside the execution lock, before reuse of a worker. */
public interface ExecutionChecks<T> {
    void ready(JsonNode envelope) throws IOException;
    T result(JsonNode response, JsonNode request) throws IOException;
}
