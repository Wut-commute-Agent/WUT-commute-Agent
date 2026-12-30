package cn.edu.wut.commute.query;

public record PlaceId(String value) {
    public PlaceId {
        if (value == null || value.isBlank()) throw new InputException(InputException.Reason.MISSING_PLACE);
    }
}
