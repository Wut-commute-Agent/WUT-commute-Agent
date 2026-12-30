package cn.edu.wut.commute.planner.execution;

import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

class PlannerExecutionMetricsTest {
    @Test void versionsCannotRetainRawMessagesAndUnknownResourcesRemainUnknown() {
        var metrics = new PlannerExecutionMetrics();
        metrics.versions("PRIVATE-ORIGIN\nPRIVATE-RESPONSE", "PRIVATE-ENV=".repeat(20));
        metrics.resources(new PlannerResourceSampler.Sample(null, null));
        var snapshot = metrics.snapshot();
        assertEquals("unmeasured", snapshot.graphVersion());
        assertEquals("unmeasured", snapshot.schemaVersion());
        assertNull(snapshot.resources().processes());
        assertNull(snapshot.resources().rssBytes());
        assertThrows(IllegalArgumentException.class, () -> metrics.rejected("PRIVATE-PLACE", 1));
        assertEquals(0, metrics.snapshot().requests());
    }

    @Test void recentP95IsBoundedButLifetimeCountsAreNotEvicted() {
        var metrics = new PlannerExecutionMetrics();
        for (int i = 0; i < 5000; i++) metrics.completed("success", i, (long) i, i);
        var snapshot = metrics.snapshot();
        assertEquals(5000, snapshot.requests());
        assertEquals(4096, snapshot.total().retained());
        assertEquals(5000, snapshot.total().samples());
        assertEquals(4795, snapshot.total().p95Nanos());
        assertThrows(UnsupportedOperationException.class, () -> snapshot.outcomes().put("private-place", 1L));
    }

    @Test void separatesQueueExecutionAndTotalAndNeverInventsAlgorithmTime() {
        var metrics = new PlannerExecutionMetrics();
        metrics.completed("success", 20, 80L, 100);
        metrics.completed("timeout", 300, null, 300);
        metrics.rejected("busy", 7);
        var snapshot = metrics.snapshot();
        assertEquals(3, snapshot.requests());
        assertEquals(1, snapshot.rejections());
        assertEquals(1, snapshot.outcomes().get("success"));
        assertEquals(1, snapshot.outcomes().get("timeout"));
        assertEquals(1, snapshot.outcomes().get("busy"));
        assertEquals(300, snapshot.queue().p95Nanos());
        assertEquals(80, snapshot.execution().p95Nanos());
        assertEquals(300, snapshot.total().p95Nanos());
        assertEquals(2, snapshot.queue().samples());
        assertEquals(1, snapshot.execution().samples());
        assertEquals(3, snapshot.total().samples());
        assertNull(snapshot.algorithmNanos(), "No trusted independent algorithm timer exists");
    }
}
