package cn.edu.wut.commute.planner;

import cn.edu.wut.commute.query.*;
import java.util.List;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.*;

class PlannerAdapterTest {
    private static final TripRequest TRIP = new TripRequest(new PlaceId("a"), new PlaceId("b"), new TravelTime.DepartNow());

    @Test
    void busyRejectionDoesNotProbeProcessResources() {
        var adapter = new PlannerAdapter(new PlannerTransport<PlanningResult>() {
            public boolean available() { return fail("Resource probe before admission"); }
            public PlanningResult run(byte[] request) throws BusyException { throw new BusyException(); }
            public void close() {}
        });
        assertEquals(QueryFailure.Category.BUSY, assertThrows(QueryFailure.class, () -> adapter.plan(TRIP)).category());
    }

    @Test
    void validatedArrivalUsesOnlyExistingMinuteProtocol() {
        var transport = new PlannerTransport<PlanningResult>() {
            public boolean available() { return true; }
            public PlanningResult run(byte[] request) {
                var raw = tools.jackson.databind.json.JsonMapper.builder().build().readTree(request);
                assertEquals("2026-12-29T08:30+08:00", raw.at("/time/value").stringValue());
                assertEquals("arrive_by", raw.at("/time/mode").stringValue());
                return new PlanningResult.NoRoute(List.of());
            }
            public void close() {}
        };
        var trip = new TripRequest(new PlaceId("a"), new PlaceId("b"),
                new TravelTime.ArriveBy(java.time.OffsetDateTime.parse("2026-12-29T08:30:49.123+08:00")));
        assertInstanceOf(PlanningResult.NoRoute.class, new PlannerAdapter(transport).plan(trip));
    }

    @Test
    void verifiedResultsAreNotRecheckedAfterTheExecutionLeaseHasEnded() {
        var adapter = new PlannerAdapter(new PlannerTransport<PlanningResult>() {
            public boolean available() { return fail("Trust checks belong inside the execution lease, not after it"); }
            public PlanningResult run(byte[] request) {
                return new PlanningResult.NoRoute(List.of());
            }
            public void close() {}
        });
        assertInstanceOf(PlanningResult.NoRoute.class, adapter.plan(TRIP));
    }
}
