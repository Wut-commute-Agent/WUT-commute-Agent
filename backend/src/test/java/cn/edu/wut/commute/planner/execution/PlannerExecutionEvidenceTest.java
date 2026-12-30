package cn.edu.wut.commute.planner.execution;

import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

class PlannerExecutionEvidenceTest {
    private static long deadline() { return System.nanoTime() + TimeUnit.SECONDS.toNanos(2); }
    private static PlannerCli.ExecutionEvent rejected(long sequence) {
        return new PlannerCli.ExecutionEvent(sequence, sequence, 0, "REJECTED", 0, 0, 0, "unavailable");
    }

    static void fullCaptureHasAnExactLimitWhileOrdinaryHistoryKeepsItsGap() {
        var written = new AtomicInteger();
        var evidence = new PlannerExecutionEvidence(true, (events, deadline) -> {
            written.set(events.size());
            assertEquals(1, events.get(0).sequence());
            assertEquals(32768, events.get(events.size() - 1).sequence());
            assertThrows(UnsupportedOperationException.class, () -> events.clear());
        });
        for (int i = 1; i <= 32768; i++) evidence.record(rejected(i));
        assertEquals(256, evidence.after(0).size());
        assertEquals(32513, evidence.after(0).get(0).sequence());
        evidence.finish(deadline(), true);
        evidence.requireComplete();
        evidence.finish(deadline(), true);
        assertEquals(32768, written.get());
    }

    @Test void oneEventOverLimitFailsRatherThanExportingTruncatedSuccess() {
        var writes = new AtomicInteger();
        var evidence = new PlannerExecutionEvidence(true, (events, deadline) -> writes.incrementAndGet());
        for (int i = 1; i <= 32769; i++) evidence.record(rejected(i));
        assertThrows(IllegalStateException.class, () -> evidence.finish(deadline(), true));
        assertThrows(IllegalStateException.class, evidence::requireComplete);
        assertEquals(0, writes.get());
    }

    @Test void unconfirmedResourcesOrExpiredWindowCannotProduceAnArtifact() {
        var writes = new AtomicInteger();
        var evidence = new PlannerExecutionEvidence(true, (events, deadline) -> writes.incrementAndGet());
        assertThrows(IllegalStateException.class, () -> evidence.finish(deadline(), false));
        assertThrows(IllegalStateException.class, () -> evidence.finish(System.nanoTime() - 1, true));
        assertEquals(0, writes.get());
    }

    @Test void blockedFilesystemCannotExtendTheCallersCloseBudgetOrAllowSuccessfulRepeat() throws Exception {
        var entered = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        var exited = new CountDownLatch(1);
        var evidence = new PlannerExecutionEvidence(true, (events, deadline) -> {
            entered.countDown();
            try {
                boolean done = false;
                while (!done) {
                    try { release.await(); done = true; } catch (InterruptedException ignored) { }
                }
            } finally { exited.countDown(); }
        });
        long start = System.nanoTime();
        try {
            assertThrows(IllegalStateException.class,
                    () -> evidence.finish(start + TimeUnit.MILLISECONDS.toNanos(100), true));
            assertTrue(entered.await(1, TimeUnit.SECONDS));
            assertTrue(System.nanoTime() - start < TimeUnit.SECONDS.toNanos(1));
            assertThrows(IllegalStateException.class, evidence::requireComplete);
            assertThrows(IllegalStateException.class, () -> evidence.finish(deadline(), true));
        } finally {
            release.countDown();
            assertTrue(exited.await(1, TimeUnit.SECONDS));
        }
        assertThrows(IllegalStateException.class, evidence::requireComplete);
    }

    @Test void filesystemErrorsNeverExposeTheirOriginalMessageOrPath() {
        var evidence = new PlannerExecutionEvidence(true, (events, deadline) -> {
            throw new java.io.IOException("PRIVATE-PATH PRIVATE-RESPONSE PRIVATE-ENV");
        });
        var failure = assertThrows(IllegalStateException.class, () -> evidence.finish(deadline(), true));
        assertEquals("Planner execution evidence failed", failure.getMessage());
        assertNull(failure.getCause());
        assertEquals(0, failure.getSuppressed().length);
    }
}
