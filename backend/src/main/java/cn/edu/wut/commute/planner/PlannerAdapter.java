package cn.edu.wut.commute.planner;

import java.io.IOException;
import java.util.Objects;
import java.util.concurrent.TimeoutException;
import cn.edu.wut.commute.query.*;

/** Typed query boundary; protocol and execution failures never become a no-route result. */
public final class PlannerAdapter implements RoutePlanner {
    private final PlannerTransport<PlanningResult> transport;

    public PlannerAdapter(PlannerTransport<PlanningResult> transport) { this.transport = Objects.requireNonNull(transport); }

    public PlanningResult plan(TripRequest request) {
        try {
            return transport.run(PlannerProtocol.request(request));
        } catch (PlannerTransport.BusyException e) {
            throw new QueryFailure(QueryFailure.Category.BUSY);
        } catch (PlannerTransport.UnavailableException e) {
            throw new QueryFailure(switch (e.reason()) {
                case GENERAL -> QueryFailure.Unavailability.GENERAL;
                case PREPARING -> QueryFailure.Unavailability.PREPARING;
                case RECOVERING -> QueryFailure.Unavailability.RECOVERING;
            });
        } catch (TimeoutException e) {
            throw new QueryFailure(QueryFailure.Category.TIMEOUT);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new QueryFailure(QueryFailure.Category.INTERRUPTED);
        } catch (IOException | tools.jackson.core.JacksonException | IllegalArgumentException e) {
            throw new QueryFailure(QueryFailure.Category.INVALID_RESPONSE);
        }
    }
}
