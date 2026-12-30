package cn.edu.wut.commute.query;

import java.util.List;
import java.util.Objects;

/** Catalog capability needed by the query, independent of snapshot storage. */
public interface PlaceDirectory {
    boolean available();
    boolean contains(PlaceId id);
    /** Immutable selected metadata; availability is checked separately, not by reading metadata. */
    Snapshot snapshot();
    record Place(PlaceId id, String name, String campus) {
        public Place {
            Objects.requireNonNull(id);
            if (name == null || name.isBlank() || campus == null || campus.isBlank()) throw new IllegalArgumentException("Invalid place");
        }
    }
    record Snapshot(String graphVersion, List<Place> places) {
        public Snapshot {
            if (graphVersion == null || graphVersion.isBlank()) throw new IllegalArgumentException("Missing graph version");
            places = List.copyOf(places);
        }
    }
}
