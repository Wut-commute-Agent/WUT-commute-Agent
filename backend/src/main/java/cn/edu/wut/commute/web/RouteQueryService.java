package cn.edu.wut.commute.web;

import java.time.OffsetDateTime;
import java.time.format.DateTimeParseException;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import cn.edu.wut.commute.query.*;
import cn.edu.wut.commute.web.RouteQueryController.*;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;

/** HTTP compatibility mapping lives at the web edge; health never submits a query. */
@Service
public final class RouteQueryService {
    private static final Logger LOG = LoggerFactory.getLogger(RouteQueryService.class);
    private static final Map<String, String> LEGACY_IDS = Map.of("鉴湖主楼", "jh_aite", "爱特楼", "jh_aite", "博学主楼", "nh_bohu_zhu");
    private final RouteQuery queries;

    public RouteQueryService(RouteQuery queries) { this.queries = Objects.requireNonNull(queries); }

    public Directory places() {
        var snapshot = queries.places();
        return new Directory(snapshot.graphVersion(), snapshot.places().stream()
                .map(p -> new Place(p.id().value(), p.name(), p.campus())).toList());
    }

    public String graphVersion() { return queries.graphVersion(); }

    private String diagnosticGraphVersion() {
        try { return graphVersion(); }
        catch (QueryFailure unavailable) { return "unavailable"; }
    }

    public RouteResponse query(RouteRequest request) {
        if (request == null || blank(request.origin()) || blank(request.destination())) badRequest("起点和终点不能为空");
        String origin = LEGACY_IDS.get(request.origin());
        String destination = LEGACY_IDS.get(request.destination());
        if (origin == null || destination == null) badRequest("请选择不同的已支持地点");
        var trip = new TripRequest(new PlaceId(origin), new PlaceId(destination), new TravelTime.DepartNow());
        return execute(trip, result -> {
            if (!(result instanceof PlanningResult.Planned planned)) {
                return new RouteResponse(false, "NO_ROUTE", request.origin(), request.destination(), null, null, null, null, List.of());
            }
            var best = planned.journeys().stream().filter(j -> j.id().equals(planned.bestJourneyId())).findFirst().orElseThrow();
            boolean walking = best.legs().stream().allMatch(l -> l.mode().equals("walk"));
            return new RouteResponse(false, "OK", request.origin(), request.destination(), walking ? "WALK" : "MIXED",
                    Math.toIntExact(best.summary().total().toMinutes()), best.summary().costCny(), best.summary().arriveAt().toString(),
                    best.legs().stream().map(l -> new RouteLeg(l.mode(), l.from().name(), l.to().name(), Math.toIntExact(l.duration().toMinutes()))).toList());
        });
    }

    public ManualRouteResponse query(ManualRouteRequest request) {
        if (request == null || blank(request.originId())) badRequest("请选择起点");
        if (blank(request.destinationId())) badRequest("请选择终点");
        TravelTime time;
        if ("depart_now".equals(request.timeMode())) {
            if (request.timeValue() != null) throw new InputException(InputException.Reason.UNEXPECTED_TIME);
            time = new TravelTime.DepartNow();
        } else if ("arrive_by".equals(request.timeMode())) {
            if (blank(request.timeValue())) throw new InputException(InputException.Reason.MISSING_TIME);
            try { time = new TravelTime.ArriveBy(OffsetDateTime.parse(request.timeValue())); }
            catch (DateTimeParseException e) { throw new InputException(InputException.Reason.INVALID_TIME); }
        } else {
            throw new InputException(InputException.Reason.INVALID_TIME_MODE);
        }
        var trip = new TripRequest(new PlaceId(request.originId()), new PlaceId(request.destinationId()), time);
        return execute(trip, result -> ManualRouteMapper.map(result, graphVersion()));
    }

    private <T> T execute(TripRequest request, java.util.function.Function<PlanningResult, T> projection) {
        long started = System.nanoTime();
        String id = PlannerDiagnostics.requestId();
        String outcome = "unavailable";
        try {
            var result = queries.query(request);
            T response = projection.apply(result);
            outcome = result instanceof PlanningResult.Planned ? "OK" : "NO_ROUTE";
            return response;
        } catch (QueryFailure e) {
            outcome = e.category().name().toLowerCase(java.util.Locale.ROOT);
            throw e;
        } catch (InputException e) {
            outcome = "invalid_input";
            throw e;
        } finally {
            LOG.info("planner request_id={} backend=cpp graph_version={} elapsed_ms={} outcome={}",
                    id, diagnosticGraphVersion(), (System.nanoTime() - started) / 1_000_000, outcome);
        }
    }
    private static boolean blank(String value) { return value == null || value.isBlank(); }
    private static void badRequest(String message) { throw new PlannerHttpException(HttpStatus.BAD_REQUEST, "INVALID_INPUT", message); }
}
