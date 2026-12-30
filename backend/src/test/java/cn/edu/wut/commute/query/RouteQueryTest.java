package cn.edu.wut.commute.query;

import java.time.Clock;
import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.List;
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

class RouteQueryTest {
    private static final OffsetDateTime NOW = OffsetDateTime.parse("2026-12-27T08:00:00+08:00");
    private final PlaceDirectory directory = new PlaceDirectory() {
        public boolean available() { return true; }
        public boolean contains(PlaceId id) { return List.of("a", "b").contains(id.value()); }
        public Snapshot snapshot() { return new Snapshot("test", List.of(new Place(new PlaceId("a"), "A", "校区"), new Place(new PlaceId("b"), "B", "校区"))); }
    };
    private RouteQuery queries() {
        return new RouteQuery(directory, request -> new PlanningResult.NoRoute(List.of()), Clock.fixed(NOW.toInstant(), ZoneOffset.UTC));
    }
    @Test
    void conditionValuesRejectBlankSamePlaceAndNonBeijingTime() {
        assertThrows(InputException.class, () -> new PlaceId(" "));
        assertThrows(InputException.class, () -> new TripRequest(new PlaceId("a"), new PlaceId("a"), new TravelTime.DepartNow()));
        assertThrows(InputException.class, () -> new TravelTime.ArriveBy(NOW.withOffsetSameInstant(ZoneOffset.UTC)));
        assertEquals(InputException.Reason.UNKNOWN_PLACE, assertThrows(InputException.class, () -> queries().query(new TripRequest(new PlaceId("a"), new PlaceId("missing"), new TravelTime.DepartNow()))).reason());
    }
    @Test
    void resultsKeepRecommendationAndFastestReferenceMutuallyExclusiveAndImmutable() {
        var warnings = new java.util.ArrayList<>(List.of("estimate"));
        var legs = new java.util.ArrayList<>(List.of(new Journey.Leg("walk", new Journey.Place("a", "A", null, null), new Journey.Place("b", "B", null, null), NOW, NOW.plusMinutes(2), java.time.Duration.ofMinutes(2), null, null, null, null, List.of(), List.of(), List.of(), null, null, null, null, List.of())));
        var summary = new Journey.Summary(NOW, NOW.plusMinutes(2), java.time.Duration.ofMinutes(2), null, null, null, null, null, null, null);
        var journey = new Journey("fast", null, null, List.of("walk"), summary, null, null, legs, null, null, null, List.of());
        var candidates = new java.util.ArrayList<>(List.of(journey));
        var planned = new PlanningResult.Planned("fast", candidates, warnings);
        var miss = new PlanningResult.DeadlineInfeasible(journey, warnings);
        candidates.clear(); warnings.clear(); legs.clear();
        assertEquals(1, planned.journeys().size());
        assertEquals(List.of("estimate"), miss.warnings());
        assertEquals(1, miss.fastestReference().legs().size());
        assertNull(journey.summary().costCny(), "unknown cost is not zero");
        assertThrows(UnsupportedOperationException.class, () -> planned.journeys().clear());
        assertThrows(IllegalArgumentException.class, () -> new PlanningResult.Planned("missing", List.of(journey), List.of()));
        assertThrows(IllegalArgumentException.class, () -> new PlanningResult.Planned("fast", List.of(journey, journey), List.of()));
        assertThrows(IllegalArgumentException.class, () -> new Journey.Summary(NOW, NOW.plusMinutes(2), java.time.Duration.ofMinutes(-1), null, null, null, null, null, null, null));
        assertInstanceOf(PlanningResult.DeadlineInfeasible.class, new PlanningResult.DeadlineInfeasible(null, List.of()));
        var clock = Clock.fixed(NOW.toInstant(), ZoneOffset.UTC);
        var arriveBy = new TripRequest(new PlaceId("a"), new PlaceId("b"), new TravelTime.ArriveBy(NOW.plusHours(1)));
        assertSame(miss, new RouteQuery(directory, request -> miss, clock).query(arriveBy), "The fastest reference is not promoted or recomputed by the core");
        assertSame(planned, new RouteQuery(directory, request -> planned, clock).query(arriveBy), "Keep the planner's recommendation and ordering");
    }
    @Test
    void technicalFailureIsNotNoRouteAndCompletedResultsDoNotReopenTheTrustDecision() {
        var request = new TripRequest(new PlaceId("a"), new PlaceId("b"), new TravelTime.DepartNow());
        var clock = Clock.fixed(NOW.toInstant(), ZoneOffset.UTC);
        var broken = new RouteQuery(directory, ignored -> { throw new QueryFailure(QueryFailure.Category.TIMEOUT); }, clock);
        assertEquals(QueryFailure.Category.TIMEOUT, assertThrows(QueryFailure.class, () -> broken.query(request)).category());
        var available = new java.util.concurrent.atomic.AtomicBoolean(true);
        var changing = new PlaceDirectory() {
            public boolean available() { return available.get(); }
            public boolean contains(PlaceId id) { return directory.contains(id); }
            public Snapshot snapshot() { return directory.snapshot(); }
        };
        var changed = new RouteQuery(changing, ignored -> { available.set(false); return new PlanningResult.NoRoute(List.of()); }, clock);
        assertInstanceOf(PlanningResult.NoRoute.class, changed.query(request), "The planner completed snapshot verification within its lease");
        assertEquals(QueryFailure.Category.UNAVAILABLE, assertThrows(QueryFailure.class, () -> changed.query(request)).category(), "A subsequent request still requires a valid directory");
    }
    @Test
    void initiallyUnavailableDirectoryCannotRecoverIntoAnUncheckedQuery() {
        var availability = new java.util.concurrent.atomic.AtomicInteger();
        var recovering = new PlaceDirectory() {
            public boolean available() { return availability.getAndIncrement() > 0; }
            public boolean contains(PlaceId id) { return directory.contains(id); }
            public Snapshot snapshot() { return directory.snapshot(); }
        };
        var planned = new java.util.concurrent.atomic.AtomicBoolean();
        var query = new RouteQuery(recovering, ignored -> {
            planned.set(true);
            return new PlanningResult.NoRoute(List.of());
        }, Clock.fixed(NOW.toInstant(), ZoneOffset.UTC));
        var request = new TripRequest(new PlaceId("a"), new PlaceId("missing"), new TravelTime.DepartNow());
        assertEquals(QueryFailure.Category.UNAVAILABLE, assertThrows(QueryFailure.class, () -> query.query(request)).category());
        assertFalse(planned.get(), "An unavailable directory must prevent planner execution");
    }
    @Test
    void arrivalWindowUsesTheClockInstantAndAcceptsExactlySeventyTwoHours() {
        assertInstanceOf(PlanningResult.NoRoute.class, queries().query(new TripRequest(new PlaceId("a"), new PlaceId("b"), new TravelTime.ArriveBy(NOW.plusHours(72)))));
        assertEquals(InputException.Reason.EXPIRED, assertThrows(InputException.class, () -> queries().query(new TripRequest(new PlaceId("a"), new PlaceId("b"), new TravelTime.ArriveBy(NOW)))).reason());
        assertEquals(InputException.Reason.OUTSIDE_WINDOW, assertThrows(InputException.class, () -> queries().query(new TripRequest(new PlaceId("a"), new PlaceId("b"), new TravelTime.ArriveBy(NOW.plusHours(72).plusNanos(1))))).reason());
    }
}
