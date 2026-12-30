package cn.edu.wut.commute.query;

import java.time.Duration;
import java.time.OffsetDateTime;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

class JourneyTest {
    private static final OffsetDateTime START = OffsetDateTime.parse("2026-12-27T23:59:00+08:00");
    private static Journey.Leg leg(String from, String to, OffsetDateTime start, List<List<Double>> geometry) {
        return new Journey.Leg("walk", new Journey.Place(from, from, null, null), new Journey.Place(to, to, null, null),
                start, start.plusMinutes(1), Duration.ofMinutes(1), null, null, null, null, List.of(), List.of(), geometry, null, null, null, null, List.of());
    }
    private static Journey journey(List<Journey.Leg> legs) {
        return new Journey("route", null, null, List.of("walk"), new Journey.Summary(START, START.plusMinutes(2), Duration.ofMinutes(2),
                null, null, null, null, null, null, null), null, null, legs, null, null, null, List.of());
    }
    @Test
    void routeCannotContainDisconnectedPlacesOrTimelineEvenAcrossMidnight() {
        assertDoesNotThrow(() -> journey(List.of(leg("a", "b", START, List.of()), leg("b", "c", START.plusMinutes(1), List.of()))));
        assertThrows(IllegalArgumentException.class, () -> journey(List.of(leg("a", "b", START, List.of()), leg("wrong", "c", START.plusMinutes(1), List.of()))));
        assertThrows(IllegalArgumentException.class, () -> journey(List.of(leg("a", "b", START, List.of()), leg("b", "c", START.plusMinutes(2), List.of()))));
        assertThrows(IllegalArgumentException.class, () -> journey(List.of(leg("a", "b", START, List.of()))));
    }
    @Test
    void mutableGeometryAndScoresCannotAlterAnExistingEstimate() {
        var point = new ArrayList<>(List.of(114.0, 30.0));
        var geometry = new ArrayList<List<Double>>(List.of(point));
        var leg = leg("a", "b", START, geometry);
        var breakdown = new LinkedHashMap<String, Double>(); breakdown.put("walk", 1.0);
        var score = new Journey.Score(1.0, breakdown, List.of("estimate"));
        point.set(0, 0.0); geometry.clear(); breakdown.clear();
        assertEquals(List.of(List.of(114.0, 30.0)), leg.geometry());
        assertEquals(1.0, score.breakdown().get("walk"));
        assertThrows(UnsupportedOperationException.class, () -> leg.geometry().get(0).clear());
        assertThrows(UnsupportedOperationException.class, () -> score.breakdown().clear());
        assertThrows(IllegalArgumentException.class, () -> new Journey.Place("a", "A", 181.0, 30.0));
        assertThrows(IllegalArgumentException.class, () -> new Journey.OnTime(Double.NaN, "safe", null, null, List.of()));
    }
}
