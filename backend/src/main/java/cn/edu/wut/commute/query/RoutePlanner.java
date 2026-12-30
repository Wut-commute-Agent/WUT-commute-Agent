package cn.edu.wut.commute.query;

/** Route calculation and recommendation belong to the external planner.
 * Returns only verified results for the selected snapshot and conditions. Implementations
 * complete trust, snapshot and budget checks before releasing their execution lease.
 */
@FunctionalInterface
public interface RoutePlanner {
    PlanningResult plan(TripRequest request);
}
