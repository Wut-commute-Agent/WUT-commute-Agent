package cn.edu.wut.commute.web;

import java.util.List;

import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class RouteQueryController {
    private final RouteQueryService queries;

    public RouteQueryController(RouteQueryService queries) {
        this.queries = queries;
    }

    @GetMapping("/api/v1/places")
    public Directory places() { return queries.places(); }

    public record Place(String id, String name, String campus) {}
    public record Directory(String graphVersion, List<Place> places) {}

    @PostMapping("/api/v1/route-queries")
    public ResponseEntity<ManualRouteResponse> manualQuery(@RequestBody tools.jackson.databind.JsonNode body) {
        if (body == null || !body.isObject()) throw new org.springframework.web.server.ResponseStatusException(
                org.springframework.http.HttpStatus.BAD_REQUEST, "请填写查询条件");
        var allowed = java.util.Set.of("originId", "destinationId", "timeMode", "timeValue");
        for (String name : body.propertyNames()) {
            if (!allowed.contains(name)) throw new org.springframework.web.server.ResponseStatusException(
                    org.springframework.http.HttpStatus.BAD_REQUEST, "不支持的查询条件");
        }
        var request = new ManualRouteRequest(stringField(body, "originId"), stringField(body, "destinationId"),
                stringField(body, "timeMode"), stringField(body, "timeValue"));
        var response = queries.query(request);
        return ResponseEntity.ok().header("X-Planner-Backend", "cpp")
                .header("X-Graph-Version", response.graphVersion()).body(response);
    }

    private static String stringField(tools.jackson.databind.JsonNode body, String name) {
        var value = body.path(name);
        if (value.isNull() || value.isMissingNode()) return null;
        if (!value.isString()) throw new org.springframework.web.server.ResponseStatusException(
                org.springframework.http.HttpStatus.BAD_REQUEST, "查询字段格式错误");
        return value.stringValue();
    }

    public record ManualRouteRequest(String originId, String destinationId, String timeMode, String timeValue) {}

    @PostMapping("/api/route-queries")
    public ResponseEntity<RouteResponse> query(@RequestBody tools.jackson.databind.JsonNode body) {
        if (body == null || !body.isObject()) throw new org.springframework.web.server.ResponseStatusException(
                org.springframework.http.HttpStatus.BAD_REQUEST, "请填写查询条件");
        for (String name : body.propertyNames()) {
            if (!java.util.Set.of("origin", "destination").contains(name)) throw new org.springframework.web.server.ResponseStatusException(
                    org.springframework.http.HttpStatus.BAD_REQUEST, "不支持的查询条件");
        }
        var request = new RouteRequest(stringField(body, "origin"), stringField(body, "destination"));
        var response = queries.query(request);
        return ResponseEntity.ok().header("X-Planner-Backend", "cpp")
                .header("X-Graph-Version", queries.graphVersion()).body(response);
    }

    public record RouteRequest(String origin, String destination) {
    }

    public record RouteResponse(boolean mock, String status, String origin, String destination,
                                String mode, Integer durationMinutes, Integer costCny,
                                String arriveAt, List<RouteLeg> legs) {
    }

    public record RouteLeg(String mode, String from, String to, int minutes) {
    }
}
