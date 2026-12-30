package cn.edu.wut.commute.query;

import java.time.Duration;
import java.time.OffsetDateTime;
import java.util.List;
import java.util.Map;
import java.util.Objects;

/** Validated planner estimate, never a Java-generated or re-ranked route.
 * Optional details preserve what the v0.2 source actually knows (including unknown cost).
 */
public record Journey(String id, String label, String title, List<String> modes, Summary summary,
                      OnTime onTime, Score score, List<Leg> legs, RoutePath path,
                      WeatherAdjustment weatherAdjustment, String confidence, List<String> unverifiedConditions) {
    public Journey {
        text(id);
        modes = List.copyOf(modes);
        Objects.requireNonNull(summary);
        legs = List.copyOf(legs);
        if (legs.isEmpty()) throw new IllegalArgumentException("Missing legs");
        var cursor = summary.departAt();
        String previous = legs.get(0).from().id();
        for (var leg : legs) {
            if (!previous.equals(leg.from().id()) || !cursor.isEqual(leg.startAt())) {
                throw new IllegalArgumentException("Disconnected journey");
            }
            previous = leg.to().id();
            cursor = leg.endAt();
        }
        if (!cursor.isEqual(summary.arriveAt())) throw new IllegalArgumentException("Inconsistent arrival");
        unverifiedConditions = List.copyOf(unverifiedConditions);
    }
    public record Summary(OffsetDateTime departAt, OffsetDateTime arriveAt, Duration total,
                          Duration walk, Duration waitTime, Duration ride, Integer walkMeters,
                          Integer boardings, Integer transfers, Integer costCny) {
        public Summary {
            Objects.requireNonNull(departAt); Objects.requireNonNull(arriveAt); duration(total);
            if (!Duration.between(departAt, arriveAt).equals(total)) throw new IllegalArgumentException("Inconsistent duration");
            optionalDuration(walk); optionalDuration(waitTime); optionalDuration(ride);
            nonnegative(walkMeters); nonnegative(boardings); nonnegative(transfers); nonnegative(costCny);
        }
    }
    public record OnTime(Double probability, String level, OffsetDateTime deadline, OffsetDateTime latestDepartAt, List<String> assumptions) {
        public OnTime {
            if (probability != null && (!Double.isFinite(probability) || probability < 0 || probability > 1)) throw new IllegalArgumentException("Invalid probability");
            if (!List.of("safe", "tight", "late", "unknown").contains(level)) throw new IllegalArgumentException("Invalid level");
            assumptions = List.copyOf(assumptions);
        }
    }
    public record Score(double total, Map<String, Double> breakdown, List<String> reasons) {
        public Score {
            if (!Double.isFinite(total)) throw new IllegalArgumentException("Invalid score");
            breakdown = Map.copyOf(breakdown);
            if (breakdown.values().stream().anyMatch(v -> !Double.isFinite(v))) throw new IllegalArgumentException("Invalid score");
            reasons = List.copyOf(reasons);
        }
    }
    public record RoutePath(List<String> nodes, List<String> waypoints, List<String> roadNames) {
        public RoutePath { nodes = List.copyOf(nodes); waypoints = List.copyOf(waypoints); roadNames = List.copyOf(roadNames); }
    }
    public record WeatherAdjustment(boolean applied, double walkSpeedFactor, int busRideDelayMinutes, List<String> notes) {
        public WeatherAdjustment {
            if (!Double.isFinite(walkSpeedFactor) || walkSpeedFactor <= 0 || busRideDelayMinutes < 0) throw new IllegalArgumentException("Invalid weather estimate");
            notes = List.copyOf(notes);
        }
    }
    public record Place(String id, String name, Double lon, Double lat) {
        public Place {
            text(id); text(name);
            if ((lon == null) != (lat == null)) throw new IllegalArgumentException("Incomplete coordinate");
            coordinate(lon, 180); coordinate(lat, 90);
        }
    }
    public record Source(String type, String updatedAt) {}
    public record Step(int index, String turn, String direction, String roadName, Double distanceMeters, Duration duration, String instruction) {
        public Step { nonnegative(index); distance(distanceMeters); optionalDuration(duration); }
    }
    public record Leg(String mode, Place from, Place to, OffsetDateTime startAt, OffsetDateTime endAt, Duration duration,
                      Double distanceMeters, String confidence, Source source, String notes, List<String> roadNames,
                      List<Step> steps, List<List<Double>> geometry, String lineId, String lineName, String vehicle,
                      String direction, List<String> stops) {
        public Leg {
            if (!List.of("walk", "wait", "campus_bus").contains(mode)) throw new IllegalArgumentException("Invalid mode");
            Objects.requireNonNull(from); Objects.requireNonNull(to); Objects.requireNonNull(startAt); Objects.requireNonNull(endAt);
            Journey.duration(duration); distance(distanceMeters);
            if (!Duration.between(startAt, endAt).equals(duration)) throw new IllegalArgumentException("Inconsistent duration");
            roadNames = List.copyOf(roadNames); steps = List.copyOf(steps);
            geometry = geometry.stream().map(point -> {
                if (point.size() != 2) throw new IllegalArgumentException("Invalid coordinate");
                coordinate(Objects.requireNonNull(point.get(0)), 180); coordinate(Objects.requireNonNull(point.get(1)), 90);
                return List.copyOf(point);
            }).toList();
            stops = List.copyOf(stops);
        }
    }
    private static void text(String value) { if (value == null || value.isBlank()) throw new IllegalArgumentException("Missing identifier or name"); }
    private static void duration(Duration value) { if (value == null || value.isNegative()) throw new IllegalArgumentException("Invalid duration"); }
    private static void optionalDuration(Duration value) { if (value != null) duration(value); }
    private static void nonnegative(Integer value) { if (value != null && value < 0) throw new IllegalArgumentException("Invalid amount"); }
    private static void distance(Double value) { if (value != null && (!Double.isFinite(value) || value < 0)) throw new IllegalArgumentException("Invalid distance"); }
    private static void coordinate(Double value, int bound) { if (value != null && (!Double.isFinite(value) || Math.abs(value) > bound)) throw new IllegalArgumentException("Invalid coordinate"); }
}
