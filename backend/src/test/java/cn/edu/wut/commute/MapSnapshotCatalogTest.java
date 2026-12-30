package cn.edu.wut.commute;

import cn.edu.wut.commute.catalog.PlaceCatalog;
import cn.edu.wut.commute.query.PlaceId;
import java.nio.file.*;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import static org.junit.jupiter.api.Assertions.*;

class MapSnapshotCatalogTest {
    @TempDir Path temp;
    private Path graph(String content) throws Exception { return Files.writeString(temp.resolve("graph.json"), content); }
    @Test void renamedAndAddedPlacesDoNotRequireLegacyLocationsAndSnapshotCannotBeMutated() throws Exception {
        var catalog = new PlaceCatalog(graph("{\"version\":\"isolated-v2\",\"roads\":[{\"ignored\":[1,2,3]}],\"nodes\":[{\"id\":\"new\",\"name\":\"Renamed\",\"campus\":\"North\"}]}"));
        assertEquals("isolated-v2", catalog.snapshot().graphVersion());
        assertEquals("Renamed", catalog.snapshot().places().get(0).name());
        assertTrue(catalog.contains(new PlaceId("new")));
        assertFalse(catalog.contains(new PlaceId("jh_aite")));
        assertThrows(UnsupportedOperationException.class, () -> catalog.snapshot().places().clear());
    }
    @Test void legacyShortNameTakesPrecedenceOverEmptyLongNameButWrongTypesAreRejected() throws Exception {
        var catalog = new PlaceCatalog(graph("{\"version\":\"custom-v1\",\"nodes\":[{\"id\":\"a\",\"name\":\"\",\"short_name\":\"Legacy\",\"campus\":\"C\"}]}"));
        assertEquals("Legacy", catalog.snapshot().places().get(0).name());
        for (String names : new String[]{"\"name\":42,\"short_name\":\"Legacy\"", "\"name\":null,\"short_name\":\"Legacy\"", "\"name\":\"Long\",\"short_name\":42", "\"name\":\"Long\",\"short_name\":\" \"", "\"name\":\"\""}) {
            Path invalid = graph("{\"version\":\"custom-v1\",\"nodes\":[{\"id\":\"a\"," + names + ",\"campus\":\"C\"}]}");
            assertThrows(java.io.IOException.class, () -> new PlaceCatalog(invalid), names);
        }
    }
    @Test void missingOrNonTextVersionIsRejectedEvenWhenTheDirectoryIsOtherwiseValid() throws Exception {
        String nodes = "\"nodes\":[{\"id\":\"a\",\"name\":\"A\",\"campus\":\"C\"}]";
        for (String metadata : new String[]{"", "\"version\":null,", "\"version\":\"\",", "\"version\":42,", "\"version\":\"a\",\"version\":\"b\","}) {
            Path invalid = graph("{" + metadata + nodes + "}");
            assertThrows(java.io.IOException.class, () -> new PlaceCatalog(invalid));
        }
    }
    @Test void versionsMustBeSafeForHttpHeadersAndSingleLineLogsWithoutRestrictingCustomLabels() throws Exception {
        var json = tools.jackson.databind.json.JsonMapper.builder().build();
        for (String version : new String[]{"release/2027: candidate-1", "custom_v2+build.42", "caf\u00e9-v1"}) {
            Path selected = graph("{\"version\":" + json.writeValueAsString(version) + ",\"nodes\":[{\"id\":\"a\",\"name\":\"A\",\"campus\":\"C\"}]}");
            assertEquals(version, new PlaceCatalog(selected).snapshot().graphVersion());
        }
        for (String version : new String[]{"v\u0000x", "v\tx", "v\nx", "v\rx", "v\u001bx", "v\u007fx", "v\u0085x", "v\u0100x", "v\ud83d\ude80"}) {
            Path invalid = graph("{\"version\":" + json.writeValueAsString(version) + ",\"nodes\":[{\"id\":\"a\",\"name\":\"A\",\"campus\":\"C\"}]}");
            assertThrows(java.io.IOException.class, () -> new PlaceCatalog(invalid), json.writeValueAsString(version));
        }
    }
    @Test void observedReplacementCannotBeSilentlyReenabledByRestoringOriginalFile() throws Exception {
        Path selected = graph("{\"version\":\"v1\",\"nodes\":[{\"id\":\"a\",\"name\":\"A\",\"campus\":\"C\"}]}");
        var catalog = new PlaceCatalog(selected);
        Path retained = Files.move(selected, temp.resolve("retained.json"));
        Files.writeString(selected, "{}");
        assertFalse(catalog.available());
        Files.move(retained, selected, StandardCopyOption.REPLACE_EXISTING);
        assertFalse(catalog.available(), "A detected replacement stays unavailable until explicit restart");
        assertTrue(new PlaceCatalog(selected).available());
    }
    @Test void invalidCandidatesCannotReplaceAnExistingSnapshotAndReplacementRequiresRestart() throws Exception {
        Path good = graph("{\"version\":\"campus-mm-0.5\",\"nodes\":[{\"id\":\"jh_aite\",\"name\":\"A\",\"campus\":\"C\"},{\"id\":\"nh_bohu_zhu\",\"name\":\"B\",\"campus\":\"C\"}]}");
        var active = new PlaceCatalog(good);
        for (String candidate : new String[]{"{}", "{\"version\":\"x\",\"nodes\":[]}", "{\"version\":3,\"nodes\":[]}", "{\"version\":\"x\",\"nodes\":[{\"id\":\"a\"}]}", "{\"version\":\"x\",\"nodes\":[{\"id\":\"a\",\"name\":\"A\",\"campus\":\"C\"},{\"id\":\"a\",\"name\":\"A\",\"campus\":\"C\"}]}"}) {
            Path bad = Files.writeString(temp.resolve("candidate.json"), candidate);
            assertThrows(Exception.class, () -> new PlaceCatalog(bad));
            assertTrue(active.available());
        }
        Path replacement = Files.writeString(temp.resolve("replacement.json"), Files.readString(good).replace("A", "Z"));
        Files.move(replacement, good, StandardCopyOption.REPLACE_EXISTING);
        assertFalse(active.available(), "Even equal-version replacement invalidates the running snapshot");
        assertEquals("A", active.snapshot().places().get(0).name());
        assertEquals("Z", new PlaceCatalog(good).snapshot().places().get(0).name());
    }
}
