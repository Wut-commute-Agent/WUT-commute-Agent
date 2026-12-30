package cn.edu.wut.commute.web;

import java.time.Duration;
import java.time.OffsetDateTime;
import java.util.List;
import cn.edu.wut.commute.query.Journey;
import cn.edu.wut.commute.query.PlanningResult;

/** Explicit HTTP projection; unknown values remain null and the fastest reference is never best. */
final class ManualRouteMapper {
    private ManualRouteMapper() {}
    static ManualRouteResponse map(PlanningResult result, String graphVersion) {
        if (result instanceof PlanningResult.Planned planned) {
            return new ManualRouteResponse("OK", graphVersion, planned.bestJourneyId(), planned.journeys().stream()
                    .map(j -> journey(j, j.id().equals(planned.bestJourneyId()))).toList(), null, planned.warnings(), null);
        }
        if (result instanceof PlanningResult.DeadlineInfeasible missed) {
            return new ManualRouteResponse("NO_ROUTE", graphVersion, null, List.of(),
                    missed.fastestReference() == null ? null : journey(missed.fastestReference(), false), missed.warnings(),
                    new ManualRouteResponse.Failure("DEADLINE_INFEASIBLE", "未找到有把握按时到达的方案"));
        }
        return new ManualRouteResponse("NO_ROUTE", graphVersion, null, List.of(), null, result.warnings(),
                new ManualRouteResponse.Failure("NO_EDGE", "未找到可行路线"));
    }
    private static ManualRouteResponse.Journey journey(Journey j, boolean best) {
        var s = j.summary(); var t = j.onTime(); var p = j.path(); var w = j.weatherAdjustment();
        return new ManualRouteResponse.Journey(j.id(), j.label(), j.title(), best, j.modes(),
                new ManualRouteResponse.Summary(time(s.departAt()), time(s.arriveAt()), minutes(s.total()), minutes(s.walk()), minutes(s.waitTime()), minutes(s.ride()), s.walkMeters(), s.boardings(), s.transfers(), s.costCny()),
                t == null ? null : new ManualRouteResponse.OnTime(t.probability(), t.level(), time(t.deadline()), time(t.latestDepartAt()), t.assumptions()),
                j.score() == null ? null : new ManualRouteResponse.Score(j.score().total(), j.score().breakdown(), j.score().reasons()), j.legs().stream().map(ManualRouteMapper::leg).toList(),
                p == null ? null : new ManualRouteResponse.RoutePath(p.nodes(), p.waypoints(), p.roadNames()),
                w == null ? null : new ManualRouteResponse.WeatherAdjustment(w.applied(), w.walkSpeedFactor(), w.busRideDelayMinutes(), w.notes()), j.confidence(), j.unverifiedConditions());
    }
    private static ManualRouteResponse.Leg leg(Journey.Leg l) {
        var source = l.source();
        return new ManualRouteResponse.Leg(l.mode(), place(l.from()), place(l.to()), time(l.startAt()), time(l.endAt()), minutes(l.duration()), l.distanceMeters(), l.confidence(),
                source == null ? null : new ManualRouteResponse.Source(source.type(), source.updatedAt()), l.notes(), l.roadNames(),
                l.steps().stream().map(s -> new ManualRouteResponse.Step(s.index(), s.turn(), s.direction(), s.roadName(), s.distanceMeters(), minutes(s.duration()), s.instruction())).toList(),
                l.geometry(), l.lineId(), l.lineName(), l.vehicle(), l.direction(), l.stops());
    }
    private static ManualRouteResponse.Place place(Journey.Place p) { return new ManualRouteResponse.Place(p.id(), p.name(), p.lon(), p.lat()); }
    private static String time(OffsetDateTime value) { return value == null ? null : value.toString(); }
    private static Integer minutes(Duration value) { return value == null ? null : Math.toIntExact(value.toMinutes()); }
}
