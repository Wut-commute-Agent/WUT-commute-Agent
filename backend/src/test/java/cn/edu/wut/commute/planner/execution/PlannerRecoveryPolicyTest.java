package cn.edu.wut.commute.planner.execution;

import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

class PlannerRecoveryPolicyTest {
    private static long seconds(long value) { return TimeUnit.SECONDS.toNanos(value); }

    @Test
    void configuredStableWindowDoesNotResetEarlyAndResetsToConfiguredInitialDelayAtTheBoundary() {
        var settings = new PlannerSettings("", "", "persistent", java.time.Duration.ofSeconds(10),
                java.time.Duration.ofSeconds(6), 65536, 1048576, 10,
                java.time.Duration.ofSeconds(3), java.time.Duration.ofSeconds(90));
        var recovery = new PlannerRecoveryPolicy(settings);
        assertEquals(seconds(3), recovery.nextDelayNanos());
        Object first = new Object();
        recovery.ready(first, 0);
        recovery.observe(first, seconds(90) - 1, true);
        assertEquals(seconds(6), recovery.nextDelayNanos(), "Default sixty seconds cannot reset a ninety-second window");
        Object second = new Object();
        recovery.ready(second, seconds(100));
        recovery.observe(second, seconds(190), true);
        assertEquals(seconds(3), recovery.nextDelayNanos(), "Exact configured boundary resets to configured initial delay");
        assertEquals(seconds(6), recovery.nextDelayNanos());
    }

    @Test
    void configuredDurationsDoubleWithoutTruncationAndAlwaysCapAtThirtySeconds() {
        for (long[] sequence : new long[][] {{1500, 3000, 6000, 12000, 24000, 30000},
                {3000, 6000, 12000, 24000, 30000, 30000}, {30000, 30000, 30000}}) {
            var settings = new PlannerSettings("", "", "persistent", java.time.Duration.ofSeconds(10),
                    java.time.Duration.ofSeconds(6), 65536, 1048576, 10,
                    java.time.Duration.ofMillis(sequence[0]), java.time.Duration.ofSeconds(600));
            var recovery = new PlannerRecoveryPolicy(settings);
            for (long millis : sequence) assertEquals(TimeUnit.MILLISECONDS.toNanos(millis), recovery.nextDelayNanos());
            for (int n = 0; n < 100_000; n++) assertEquals(seconds(30), recovery.nextDelayNanos());
            Object generation = new Object();
            recovery.ready(generation, 0);
            recovery.observe(generation, seconds(600) - 1, true);
            assertEquals(seconds(30), recovery.nextDelayNanos());
            recovery.ready(generation, seconds(700));
            recovery.observe(generation, seconds(1300), true);
            assertEquals(TimeUnit.MILLISECONDS.toNanos(sequence[0]), recovery.nextDelayNanos());
        }
    }

    @Test
    void delaysGrowToThirtySecondsAndRemainCappedWithoutOverflow() {
        var recovery = new PlannerRecoveryPolicy();
        for (long delay : new long[] {1, 2, 4, 8, 16, 30, 30, 30})
            assertEquals(seconds(delay), recovery.nextDelayNanos());
        for (int n = 0; n < 100_000; n++) assertEquals(seconds(30), recovery.nextDelayNanos());
    }

    @Test
    void briefReadyAndFiftyNineSecondsCannotResetFailures() {
        var recovery = new PlannerRecoveryPolicy();
        Object generation = new Object();
        assertEquals(seconds(1), recovery.nextDelayNanos());
        recovery.ready(generation, 0);
        recovery.observe(generation, seconds(60) - 1, true);
        assertEquals(seconds(2), recovery.nextDelayNanos());
        recovery.ready(new Object(), seconds(60));
        assertEquals(seconds(4), recovery.nextDelayNanos(), "Handshake alone is not stability");
    }

    @Test
    void readyTimeCannotAccumulateAcrossGenerationsOrUseAStaleObservation() {
        var recovery = new PlannerRecoveryPolicy();
        Object first = new Object();
        Object second = new Object();
        assertEquals(seconds(1), recovery.nextDelayNanos());
        recovery.ready(first, 0);
        recovery.observe(first, seconds(59), true);
        assertEquals(seconds(2), recovery.nextDelayNanos());
        recovery.ready(second, seconds(59));
        recovery.observe(first, seconds(120), true);
        recovery.observe(second, seconds(118), true);
        assertEquals(seconds(4), recovery.nextDelayNanos());
    }

    @Test
    void aDeadWorkerDetectedAfterSixtySecondsIsNotSixtySecondsOfStability() {
        var recovery = new PlannerRecoveryPolicy();
        Object generation = new Object();
        assertEquals(seconds(1), recovery.nextDelayNanos());
        assertEquals(seconds(2), recovery.nextDelayNanos());
        recovery.ready(generation, 0);
        recovery.observe(generation, seconds(59), true);
        recovery.observe(generation, seconds(61), false); // Died before sixty, observer was delayed.
        recovery.observe(generation, seconds(62), true); // A stale probe cannot restore lost READY.
        assertEquals(seconds(4), recovery.nextDelayNanos());
    }

    @Test
    void cleaningTimeCannotTurnAShortReadyGenerationIntoAStableOne() {
        var recovery = new PlannerRecoveryPolicy();
        Object generation = new Object();
        assertEquals(seconds(1), recovery.nextDelayNanos());
        recovery.ready(generation, 0);
        recovery.unavailable();
        recovery.observe(generation, seconds(100), true);
        assertEquals(seconds(2), recovery.nextDelayNanos());
    }

    @Test
    void monotonicTimeMayStartNegativeAndWrapWithoutLosingTheBoundary() {
        for (long start : new long[] {-seconds(100), Long.MAX_VALUE - seconds(30)}) {
            var recovery = new PlannerRecoveryPolicy();
            Object generation = new Object();
            assertEquals(seconds(1), recovery.nextDelayNanos());
            recovery.ready(generation, start);
            recovery.observe(generation, start + seconds(60), true);
            assertEquals(seconds(1), recovery.nextDelayNanos());
        }
    }

    @Test
    void onlyASameGenerationObservedAliveForSixtyMonotonicSecondsResetsFailures() {
        var recovery = new PlannerRecoveryPolicy();
        Object generation = new Object();
        assertEquals(seconds(1), recovery.nextDelayNanos());
        assertEquals(seconds(2), recovery.nextDelayNanos());
        recovery.ready(generation, seconds(10));
        recovery.observe(generation, seconds(70) - 1, true);
        recovery.observe(generation, seconds(70), true);
        assertEquals(seconds(1), recovery.nextDelayNanos(), "Stable READY at the exact sixty-second boundary resets");
        assertEquals(seconds(2), recovery.nextDelayNanos());
    }
}
