package cn.edu.wut.commute.planner;

import java.io.IOException;
import java.time.Duration;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Objects;
import cn.edu.wut.commute.query.*;
import cn.edu.wut.commute.query.Journey.*;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;

/** The v0.2 boundary: wire units, branch rules and all supplied evidence are interpreted once. */
final class PlannerProtocol {
    private static final JsonMapper JSON = JsonMapper.builder().build();
    private final String graphVersion;
    PlannerProtocol(String graphVersion) { this.graphVersion = Objects.requireNonNull(graphVersion); }

    static byte[] request(TripRequest request) {
        var raw = JSON.createObjectNode();
        raw.putObject("origin").put("node_id", request.origin().value());
        raw.putObject("destination").put("node_id", request.destination().value());
        var time = raw.putObject("time");
        if (request.time() instanceof TravelTime.ArriveBy arrival) {
            // RouteQuery checks the original instant before this lossy v0.2 conversion.
            time.put("mode", "arrive_by").put("value", arrival.deadline().truncatedTo(ChronoUnit.MINUTES).toString());
        } else {
            time.put("mode", "depart_now").putNull("value");
        }
        return JSON.writeValueAsBytes(raw);
    }

    PlanningResult result(JsonNode result, JsonNode request) throws IOException {
        try {
            require(result != null && result.isObject());
            String status = text(result.path("status"));
            require(List.of("OK", "NO_ROUTE").contains(status));
            boolean noRoute = status.equals("NO_ROUTE");
            String mode = text(request.at("/time/mode"));
            require(List.of("depart_now", "arrive_by").contains(mode));
            OffsetDateTime deadline = mode.equals("arrive_by")
                    ? OffsetDateTime.parse(text(request.at("/time/value"))).truncatedTo(ChronoUnit.MINUTES) : null;
            String origin = text(request.at("/origin/node_id"));
            String destination = text(request.at("/destination/node_id"));
            String code = noRoute ? text(result.at("/error/code")) : null;
            if (noRoute) require("NO_EDGE".equals(code) || (deadline != null && "DEADLINE_INFEASIBLE".equals(code)));
            if (!noRoute || result.has("schema_version")) require("0.2".equals(text(result.path("schema_version"))));
            var freshness = result.at("/data_freshness/graph_version");
            if (present(result.path("data_freshness"))) require(result.path("data_freshness").isObject());
            if (!(noRoute && freshness.isMissingNode())
                    && (!freshness.isString() || !graphVersion.equals(freshness.stringValue()))) {
                throw new PlannerTransport.UnavailableException();
            }
            if (result.has("request_echo")) {
                var echo = result.path("request_echo");
                require(echo.isObject());
                require(origin.equals(text(echo.at("/origin/node_id"))));
                require(destination.equals(text(echo.at("/destination/node_id"))));
                require(mode.equals(text(echo.path("time_mode"))));
                if (echo.has("deadline")) require(Objects.equals(deadline, optionalTime(echo.path("deadline"))));
                if (echo.has("weather_used")) require(echo.path("weather_used").isBoolean() && !echo.path("weather_used").booleanValue());
            }
            var weather = result.path("weather");
            if (present(weather)) {
                require(weather.isObject());
                var provided = weather.path("provided");
                if (!provided.isMissingNode()) require(provided.isBoolean() && !provided.booleanValue());
            }
            var warnings = warnings(result.path("warnings"));
            if (noRoute) {
                require(!result.hasNonNull("best_journey_id"));
                require(!result.has("journeys") || (result.path("journeys").isArray() && result.path("journeys").isEmpty()));
                if ("NO_EDGE".equals(code)) {
                    require(!result.hasNonNull("fastest_partial"));
                    return new PlanningResult.NoRoute(warnings);
                }
                Journey fastest = result.hasNonNull("fastest_partial")
                        ? journey(result.path("fastest_partial"), origin, destination, deadline, Role.FASTEST) : null;
                if (fastest != null && fastest.onTime() != null) require(List.of("late", "unknown").contains(fastest.onTime().level()));
                return new PlanningResult.DeadlineInfeasible(fastest, warnings);
            }
            require(!result.hasNonNull("error") && !result.hasNonNull("fastest_partial"));
            require(result.path("journeys").isArray() && !result.path("journeys").isEmpty());
            String best = text(result.path("best_journey_id"));
            var journeys = new ArrayList<Journey>();
            for (var candidate : result.path("journeys")) {
                var role = best.equals(text(candidate.path("journey_id"))) ? Role.RECOMMENDED : Role.ALTERNATIVE;
                journeys.add(journey(candidate, origin, destination, deadline, role));
            }
            return new PlanningResult.Planned(best, journeys, warnings);
        } catch (IllegalArgumentException | java.time.DateTimeException | tools.jackson.core.JacksonException e) {
            // Domain constructors maintain intrinsic invariants, without repeating their rules on JSON.
            throw new IOException("Invalid planner response");
        }
    }

    private enum Role { RECOMMENDED, ALTERNATIVE, FASTEST }

    private Journey journey(JsonNode node, String origin, String destination, OffsetDateTime deadline, Role role) throws IOException {
        String id = text(node.path("journey_id"));
        boolean best = role == Role.RECOMMENDED;
        String label = optionalText(node.path("label"));
        if (label != null) {
            switch (label) {
                case "recommended" -> require(best);
                case "alternative" -> require(role == Role.ALTERNATIVE);
                case "fastest" -> require(role == Role.FASTEST);
                default -> { } // Unknown optional labels carry no v0.2 role assertion.
            }
        }
        if (node.has("is_best")) require(node.path("is_best").isBoolean() && node.path("is_best").booleanValue() == best);
        var s = node.path("summary");
        var summary = new Summary(time(s.path("depart_at")), time(s.path("arrive_at")), duration(s.path("total_minutes")),
                optionalDuration(s.path("walk_minutes")), optionalDuration(s.path("wait_minutes")), optionalDuration(s.path("ride_minutes")),
                optionalInteger(s.path("walk_meters")), optionalInteger(s.path("boardings")), optionalInteger(s.path("transfers")), optionalInteger(s.path("cost_cny")));
        require(node.path("legs").isArray() && !node.path("legs").isEmpty());
        var legs = new ArrayList<Leg>();
        for (var raw : node.path("legs")) legs.add(leg(raw));
        require(origin.equals(legs.get(0).from().id()) && destination.equals(legs.get(legs.size() - 1).to().id()));
        var modes = strings(node.path("modes"));
        if (present(node.path("modes"))) require(new java.util.HashSet<>(modes).equals(legs.stream()
                .map(Leg::mode).filter(m -> !m.equals("wait")).collect(java.util.stream.Collectors.toSet())));
        long boardings = legs.stream().filter(l -> l.mode().equals("campus_bus")).count();
        if (summary.boardings() != null) require(summary.boardings() == boardings);
        if (summary.transfers() != null) require(summary.transfers() == Math.max(0, boardings - 1));
        checkDuration(summary.walk(), legs, "walk");
        checkDuration(summary.waitTime(), legs, "wait");
        checkDuration(summary.ride(), legs, "campus_bus");
        var onTime = onTime(node.path("on_time"), deadline, summary, best);
        var score = node.path("score");
        Score parsedScore = null;
        if (present(score)) {
            var breakdown = new LinkedHashMap<String, Double>();
            if (present(score.path("breakdown"))) require(score.path("breakdown").isObject());
            for (String key : List.of("time", "walk", "wait", "boarding", "weather")) {
                Double value = optionalNumber(score.path("breakdown").path(key));
                if (value != null) breakdown.put(key, value);
            }
            parsedScore = new Score(number(score.path("total")), breakdown, strings(score.path("reasons")));
        }
        var path = node.path("path");
        RoutePath parsedPath = null;
        if (present(path)) {
            require(path.isObject());
            parsedPath = new RoutePath(strings(path.path("nodes")), strings(path.path("waypoints")), strings(path.path("road_names")));
            if (!parsedPath.nodes().isEmpty()) require(origin.equals(parsedPath.nodes().get(0))
                    && destination.equals(parsedPath.nodes().get(parsedPath.nodes().size() - 1)));
        }
        var weather = node.path("weather_adjustment");
        WeatherAdjustment parsedWeather = null;
        if (present(weather)) {
            require(weather.path("applied").isBoolean());
            parsedWeather = new WeatherAdjustment(weather.path("applied").booleanValue(), number(weather.path("walk_speed_factor")),
                    integer(weather.path("bus_ride_delay_minutes")), strings(weather.path("notes")));
            // This Java request has no weather input. Never manufacture observed-weather
            // support by accepting an unsolicited adjustment or silently replacing its values.
            require(!parsedWeather.applied() && parsedWeather.walkSpeedFactor() == 1.0 && parsedWeather.busRideDelayMinutes() == 0);
        }
        return new Journey(id, label, optionalText(node.path("title")), modes, summary,
                onTime, parsedScore, legs, parsedPath, parsedWeather, optionalText(node.path("confidence")), strings(node.path("unverified_conditions")));
    }

    private static void checkDuration(Duration supplied, List<Leg> legs, String mode) throws IOException {
        if (supplied != null) require(supplied.equals(legs.stream().filter(l -> mode.equals(l.mode()))
                .map(Leg::duration).reduce(Duration.ZERO, Duration::plus)));
    }

    private static OnTime onTime(JsonNode raw, OffsetDateTime deadline, Summary summary, boolean best) throws IOException {
        // Compact recommendations may omit on_time, but their arrival is always known.
        if (best && deadline != null) require(!summary.arriveAt().isAfter(deadline));
        if (!present(raw)) return null;
        require(raw.isObject());
        var value = new OnTime(optionalNumber(raw.path("probability")), text(raw.path("level")), optionalTime(raw.path("deadline")),
                optionalTime(raw.path("latest_depart_at")), strings(raw.path("assumptions")));
        if (deadline == null) {
            require(value.probability() == null && "unknown".equals(value.level()) && value.deadline() == null && value.latestDepartAt() == null);
        } else {
            if (raw.has("deadline")) require(deadline.equals(value.deadline()));
            if (value.latestDepartAt() != null) require(!value.latestDepartAt().isAfter(deadline));
            if (best) require(!List.of("late", "unknown").contains(value.level()));
            else if (List.of("safe", "tight").contains(value.level())) require(!summary.arriveAt().isAfter(deadline));
            if ("unknown".equals(value.level())) {
                require(value.probability() == null);
            } else {
                // v0.2's reported level is a label for its already-computed probability.
                // Check consistency only; Java does not estimate probability or choose routes.
                require(value.probability() != null);
                require(switch (value.level()) {
                    case "safe" -> value.probability() >= 0.90;
                    case "tight" -> value.probability() >= 0.50 && value.probability() < 0.90;
                    case "late" -> value.probability() < 0.50;
                    default -> false;
                });
            }
        }
        return value;
    }

    private static Leg leg(JsonNode node) throws IOException {
        var geometry = new ArrayList<List<Double>>();
        var rawGeometry = node.path("geometry");
        if (present(rawGeometry)) {
            require(rawGeometry.isArray());
            for (var point : rawGeometry) {
                require(point.isArray() && point.size() == 2);
                geometry.add(List.of(number(point.get(0)), number(point.get(1))));
            }
        }
        var steps = new ArrayList<Step>();
        var rawSteps = node.path("steps");
        if (present(rawSteps)) {
            require(rawSteps.isArray());
            for (var step : rawSteps) steps.add(new Step(integer(step.path("index")), optionalText(step.path("turn")),
                    optionalText(step.path("direction")), optionalText(step.path("road_name")), optionalNumber(step.path("distance_m")),
                    optionalDuration(step.path("minutes")), optionalText(step.path("instruction"))));
        }
        if ("wait".equals(node.path("mode").asString())) require(text(node.at("/from/node_id")).equals(text(node.at("/to/node_id"))));
        var source = node.path("source");
        if (present(source)) require(source.isObject());
        return new Leg(text(node.path("mode")), place(node.path("from")), place(node.path("to")), time(node.path("start_at")), time(node.path("end_at")),
                duration(node.path("minutes")), optionalNumber(node.path("distance_m")), optionalText(node.path("confidence")),
                present(source) ? new Source(optionalText(source.path("type")), optionalText(source.path("updated_at"))) : null,
                optionalText(node.path("notes")), strings(node.path("road_names")), steps, geometry,
                optionalText(node.path("line_id")), optionalText(node.path("line_name")), optionalText(node.path("vehicle")), optionalText(node.path("direction")), strings(node.path("stops")));
    }
    private static Place place(JsonNode node) throws IOException {
        return new Place(text(node.path("node_id")), text(node.path("name")), optionalNumber(node.path("lon")), optionalNumber(node.path("lat")));
    }
    private static boolean present(JsonNode node) { return !node.isMissingNode() && !node.isNull(); }
    private static String text(JsonNode node) throws IOException {
        require(node.isString() && !node.stringValue().isBlank());
        return node.stringValue();
    }
    private static String optionalText(JsonNode node) throws IOException { return present(node) ? text(node) : null; }
    private static OffsetDateTime time(JsonNode node) throws IOException {
        var time = OffsetDateTime.parse(text(node));
        require(ZoneOffset.ofHours(8).equals(time.getOffset()) && time.getSecond() == 0 && time.getNano() == 0);
        return time;
    }
    private static OffsetDateTime optionalTime(JsonNode node) throws IOException { return present(node) ? time(node) : null; }
    private static int integer(JsonNode node) throws IOException {
        require(node.isIntegralNumber() && node.canConvertToInt() && node.intValue() >= 0);
        return node.intValue();
    }
    private static Integer optionalInteger(JsonNode node) throws IOException { return present(node) ? integer(node) : null; }
    private static Duration duration(JsonNode node) throws IOException { return Duration.ofMinutes(integer(node)); }
    private static Duration optionalDuration(JsonNode node) throws IOException { return present(node) ? duration(node) : null; }
    private static double number(JsonNode node) throws IOException {
        require(node.isNumber() && Double.isFinite(node.doubleValue()));
        return node.doubleValue();
    }
    private static Double optionalNumber(JsonNode node) throws IOException { return present(node) ? number(node) : null; }
    private static List<String> strings(JsonNode node) throws IOException {
        if (!present(node)) return List.of();
        require(node.isArray());
        var values = new ArrayList<String>();
        for (var element : node) values.add(text(element));
        return List.copyOf(values);
    }
    private static List<String> warnings(JsonNode raw) throws IOException {
        // Warnings are untrusted diagnostics, not arbitrary public copy. Keep only known,
        // non-personal v0.2 notices; unknown optional notices never echo paths/commands/data.
        var publicNotices = List.of("结果不含实时数据（无实时到站/路况）", "步行耗时与班次均为估算，未经实地实测",
                "未提供天气数据，按晴好天气估算");
        var values = new ArrayList<>(strings(raw).stream().filter(publicNotices::contains).distinct().toList());
        values.add("未接入实时天气；耗时和班次为估算，不保证准时到达");
        return List.copyOf(values);
    }
    private static void require(boolean condition) throws IOException {
        if (!condition) throw new IOException("Invalid planner protocol");
    }
}
