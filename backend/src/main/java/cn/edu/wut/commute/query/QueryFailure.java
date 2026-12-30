package cn.edu.wut.commute.query;

public final class QueryFailure extends RuntimeException {
    public enum Category { UNAVAILABLE, BUSY, TIMEOUT, INTERRUPTED, INVALID_RESPONSE }
    public enum Unavailability { GENERAL, PREPARING, RECOVERING }
    private final Category category;
    private final Unavailability unavailability;
    public QueryFailure(Category category) {
        super(category.name());
        this.category = java.util.Objects.requireNonNull(category);
        this.unavailability = Unavailability.GENERAL;
    }
    public QueryFailure(Unavailability unavailability) {
        super(Category.UNAVAILABLE.name());
        this.category = Category.UNAVAILABLE;
        this.unavailability = java.util.Objects.requireNonNull(unavailability);
    }
    public Category category() { return category; }
    public Unavailability unavailability() { return unavailability; }
}
