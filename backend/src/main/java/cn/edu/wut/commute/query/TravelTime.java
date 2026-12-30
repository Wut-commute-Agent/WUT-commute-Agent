package cn.edu.wut.commute.query;

import java.time.OffsetDateTime;
import java.time.ZoneOffset;
import java.util.Objects;

public sealed interface TravelTime {
    record DepartNow() implements TravelTime {}
    record ArriveBy(OffsetDateTime deadline) implements TravelTime {
        public ArriveBy {
            Objects.requireNonNull(deadline);
            if (!ZoneOffset.ofHours(8).equals(deadline.getOffset())) throw new InputException(InputException.Reason.BEIJING_TIME_REQUIRED);
        }
    }
}
