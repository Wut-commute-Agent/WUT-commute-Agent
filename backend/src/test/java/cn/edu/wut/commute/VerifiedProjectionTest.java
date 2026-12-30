package cn.edu.wut.commute;

import java.time.Clock;
import java.util.List;
import java.util.concurrent.atomic.AtomicBoolean;
import cn.edu.wut.commute.query.*;
import cn.edu.wut.commute.web.*;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.json.JsonMapper;
import static org.junit.jupiter.api.Assertions.*;

class VerifiedProjectionTest {
    @Test void bothEntrancesProjectTheVerifiedSnapshotWithoutReopeningTrustAfterLeaseRelease() {
        for (boolean manual : new boolean[]{true, false}) {
            var available = new AtomicBoolean(true);
            var directory = new PlaceDirectory() {
                public boolean available() { return available.get(); }
                public boolean contains(PlaceId id) { return true; }
                public Snapshot snapshot() { return new Snapshot("verified", List.of()); }
            };
            var core = new RouteQuery(directory, request -> {
                // The execution capability has completed its final check. A later change is
                // relevant to the next query, not a new trust decision outside this lease.
                available.set(false);
                return new PlanningResult.NoRoute(List.of());
            }, Clock.systemUTC());
            var controller = new RouteQueryController(new RouteQueryService(core));
            var json = JsonMapper.builder().build();
            var response = manual
                    ? controller.manualQuery(json.readTree("{\"originId\":\"jh_aite\",\"destinationId\":\"nh_bohu_zhu\",\"timeMode\":\"depart_now\",\"timeValue\":null}"))
                    : controller.query(json.readTree("{\"origin\":\"鉴湖主楼\",\"destination\":\"博学主楼\"}"));
            assertEquals(200, response.getStatusCode().value());
            assertEquals("verified", response.getHeaders().getFirst("X-Graph-Version"));
        }
    }
}
