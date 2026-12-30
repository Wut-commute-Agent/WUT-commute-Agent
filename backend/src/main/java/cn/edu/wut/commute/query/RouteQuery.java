package cn.edu.wut.commute.query;

import java.time.Clock;
import java.time.Duration;
import java.util.Objects;

/** Shared business flow; neither creates nor owns infrastructure. */
public final class RouteQuery {
    private static final Duration WINDOW = Duration.ofHours(72);
    private final PlaceDirectory directory;
    private final RoutePlanner planner;
    private final Clock clock;

    public RouteQuery(PlaceDirectory directory, RoutePlanner planner, Clock clock) {
        this.directory = Objects.requireNonNull(directory);
        this.planner = Objects.requireNonNull(planner);
        this.clock = Objects.requireNonNull(clock);
    }

    public PlanningResult query(TripRequest request) {
        Objects.requireNonNull(request);
        if (request.time() instanceof TravelTime.ArriveBy arrival) {
            var now = clock.instant();
            var deadline = arrival.deadline().toInstant();
            if (!deadline.isAfter(now)) throw new InputException(InputException.Reason.EXPIRED);
            if (deadline.isAfter(now.plus(WINDOW))) throw new InputException(InputException.Reason.OUTSIDE_WINDOW);
        }
        if (!directory.available()) throw new QueryFailure(QueryFailure.Category.UNAVAILABLE);
        if (!directory.contains(request.origin()) || !directory.contains(request.destination())) {
            throw new InputException(InputException.Reason.UNKNOWN_PLACE);
        }
        // The planning capability owns final trust/snapshot/deadline checks before releasing
        // its execution lease. Rechecking here would race a queued request on the same worker.
        return Objects.requireNonNull(planner.plan(request));
    }

    /** Immutable selected-snapshot metadata, not a new availability/trust decision. */
    public String graphVersion() { return directory.snapshot().graphVersion(); }

    public PlaceDirectory.Snapshot places() {
        if (!directory.available()) throw new QueryFailure(QueryFailure.Category.UNAVAILABLE);
        return directory.snapshot();
    }
}
