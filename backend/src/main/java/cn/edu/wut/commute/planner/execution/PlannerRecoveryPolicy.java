package cn.edu.wut.commute.planner.execution;

import java.util.concurrent.TimeUnit;

/** Recovery decisions only; its owner serializes access and schedules after confirmed cleanup. */
final class PlannerRecoveryPolicy {
    private final long initialDelayNanos;
    private final long stableWindowNanos;
    private long nextDelayNanos;
    private Object readyGeneration;
    private long readySince;

    PlannerRecoveryPolicy() { this(PlannerSettings.defaults()); }

    PlannerRecoveryPolicy(PlannerSettings settings) {
        initialDelayNanos = settings.recoveryInitialBackoff().toNanos();
        stableWindowNanos = settings.recoveryStableWindow().toNanos();
        nextDelayNanos = initialDelayNanos;
    }

    void ready(Object generation, long now) {
        readyGeneration = java.util.Objects.requireNonNull(generation);
        readySince = now;
    }

    /** Timestamp is sampled BEFORE checking liveness; detecting a dead worker late is not stability. */
    void observe(Object generation, long now, boolean alive) {
        if (readyGeneration == null || readyGeneration != generation) return;
        if (!alive) unavailable();
        else if (now - readySince >= stableWindowNanos) nextDelayNanos = initialDelayNanos;
    }

    void unavailable() { readyGeneration = null; }

    long nextDelayNanos() {
        unavailable();
        long delay = nextDelayNanos;
        nextDelayNanos = Math.min(TimeUnit.SECONDS.toNanos(30), delay * 2);
        return delay;
    }
}
