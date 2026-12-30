package cn.edu.wut.commute.query;

public final class InputException extends RuntimeException {
    public enum Reason { MISSING_PLACE, SAME_PLACE, UNKNOWN_PLACE, MISSING_TIME, INVALID_TIME, BEIJING_TIME_REQUIRED, EXPIRED, OUTSIDE_WINDOW, INVALID_TIME_MODE, UNEXPECTED_TIME }
    private final Reason reason;
    public InputException(Reason reason) {
        super(reason.name());
        this.reason = java.util.Objects.requireNonNull(reason);
    }
    public Reason reason() { return reason; }
}
