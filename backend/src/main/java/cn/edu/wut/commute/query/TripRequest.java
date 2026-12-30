package cn.edu.wut.commute.query;

import java.util.Objects;

public record TripRequest(PlaceId origin, PlaceId destination, TravelTime time) {
    public TripRequest {
        Objects.requireNonNull(origin);
        Objects.requireNonNull(destination);
        Objects.requireNonNull(time);
        if (origin.equals(destination)) throw new InputException(InputException.Reason.SAME_PLACE);
    }
}
