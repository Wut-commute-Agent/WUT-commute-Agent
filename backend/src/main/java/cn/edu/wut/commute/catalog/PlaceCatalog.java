package cn.edu.wut.commute.catalog;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.attribute.BasicFileAttributes;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import tools.jackson.core.JsonParser;
import tools.jackson.core.JsonToken;
import tools.jackson.databind.json.JsonMapper;
import cn.edu.wut.commute.query.PlaceDirectory;
import cn.edu.wut.commute.query.PlaceId;

/** One immutable catalog per configured snapshot. A changed file requires an application restart. */
public final class PlaceCatalog implements PlaceDirectory {
    private final Path graph;
    private final BasicFileAttributes fingerprint;
    private final Map<String, Place> places;
    private final Snapshot snapshot;
    private volatile boolean invalidated;

    public PlaceCatalog(Path graph) throws IOException {
        this.graph = graph.toAbsolutePath();
        var before = Files.readAttributes(this.graph, BasicFileAttributes.class);
        Map<String, Place> loaded = new LinkedHashMap<>();
        String version = null;
        boolean nodes = false;
        // Scan the whole JSON stream but retain only catalog fields, never the road network tree.
        try (var input = Files.newInputStream(this.graph); var parser = JsonMapper.builder().build().createParser(input)) {
            require(parser.nextToken() == JsonToken.START_OBJECT);
            while (parser.nextToken() != JsonToken.END_OBJECT) {
                require(parser.currentToken() == JsonToken.PROPERTY_NAME);
                String field = parser.currentName();
                parser.nextToken();
                if ("version".equals(field)) {
                    require(version == null);
                    version = text(parser);
                    // Versions are emitted unchanged in HTTP headers and diagnostic logs.
                    require(version.chars().allMatch(c -> c <= 0xff && !Character.isISOControl(c)));
                } else if ("nodes".equals(field)) {
                    require(!nodes && parser.currentToken() == JsonToken.START_ARRAY);
                    nodes = true;
                    while (parser.nextToken() != JsonToken.END_ARRAY) {
                        require(parser.currentToken() == JsonToken.START_OBJECT);
                        String id = null, name = null, shortName = null, campus = null;
                        var fields = new java.util.HashSet<String>();
                        while (parser.nextToken() != JsonToken.END_OBJECT) {
                            require(parser.currentToken() == JsonToken.PROPERTY_NAME);
                            String key = parser.currentName();
                            parser.nextToken();
                            if (List.of("id", "name", "short_name", "campus").contains(key)) {
                                require(fields.add(key));
                                require(parser.currentToken() == JsonToken.VALUE_STRING);
                                String value = parser.getString();
                                if (!"name".equals(key) && !"short_name".equals(key)) require(!value.isBlank());
                                switch (key) {
                                    case "id" -> id = value;
                                    case "name" -> name = value;
                                    case "short_name" -> shortName = value;
                                    case "campus" -> campus = value;
                                }
                            } else parser.skipChildren();
                        }
                        require(id != null && (name != null || shortName != null) && campus != null);
                        String selectedName = shortName == null ? name : shortName;
                        require(!selectedName.isBlank());
                        require(loaded.putIfAbsent(id, new Place(new PlaceId(id), selectedName, campus)) == null);
                    }
                } else parser.skipChildren();
            }
            require(parser.nextToken() == null && version != null && nodes && !loaded.isEmpty());
        } catch (tools.jackson.core.JacksonException | IllegalArgumentException e) {
            throw new IOException("Invalid catalog", e);
        }
        fingerprint = Files.readAttributes(this.graph, BasicFileAttributes.class);
        if (!same(before, fingerprint)) throw new IOException("Snapshot changed while loading");
        places = java.util.Collections.unmodifiableMap(loaded);
        snapshot = new Snapshot(version, List.copyOf(loaded.values()));
    }
    private static String text(JsonParser parser) throws IOException {
        require(parser.currentToken() == JsonToken.VALUE_STRING && !parser.getString().isBlank());
        return parser.getString();
    }
    private static void require(boolean valid) throws IOException {
        if (!valid) throw new IOException("Invalid catalog");
    }
    public boolean available() {
        if (invalidated) return false;
        try {
            if (!Files.isReadable(graph) || !same(fingerprint, Files.readAttributes(graph, BasicFileAttributes.class))) invalidated = true;
        } catch (IOException e) { invalidated = true; }
        return !invalidated;
    }
    private static boolean same(BasicFileAttributes a, BasicFileAttributes b) {
        return b.isRegularFile() && a.size() == b.size() && a.lastModifiedTime().equals(b.lastModifiedTime())
                && Objects.equals(a.fileKey(), b.fileKey());
    }
    public boolean contains(PlaceId id) { return places.containsKey(id.value()); }
    public Snapshot snapshot() { return snapshot; }
}
