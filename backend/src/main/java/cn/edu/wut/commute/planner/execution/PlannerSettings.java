package cn.edu.wut.commute.planner.execution;

import java.time.Duration;

/** Framework-independent execution settings; byte limits are absolute byte counts. */
public record PlannerSettings(String exe, String graph, String mode, Duration startupTimeout,
                              Duration shutdownTimeout, int maxInputBytes, int maxOutputBytes, int capacity,
                              Duration recoveryInitialBackoff, Duration recoveryStableWindow) {
    public PlannerSettings {
        if (exe == null || graph == null) throw new IllegalArgumentException("planner paths must not be null");
        try { java.nio.file.Path.of(exe); java.nio.file.Path.of(graph); }
        catch (java.nio.file.InvalidPathException invalid) { throw new IllegalArgumentException("invalid planner path"); }
        if (mode == null || !(mode.trim().equalsIgnoreCase("persistent") || mode.trim().equalsIgnoreCase("cli")))
            throw new IllegalArgumentException("planner mode must be persistent or cli");
        mode = mode.trim().toLowerCase(java.util.Locale.ROOT);
        checkTimeout(startupTimeout);
        checkTimeout(shutdownTimeout);
        if (maxInputBytes < 1 || maxInputBytes > 65536 || maxOutputBytes < 1 || maxOutputBytes > 1048576)
            throw new IllegalArgumentException("planner byte limit out of range");
        if (capacity < 1 || capacity > 10) throw new IllegalArgumentException("planner capacity out of range");
        if (recoveryInitialBackoff == null || recoveryInitialBackoff.compareTo(Duration.ofSeconds(1)) < 0
                || recoveryInitialBackoff.compareTo(Duration.ofSeconds(30)) > 0)
            throw new IllegalArgumentException("planner recovery initial backoff must be between 1s and 30s");
        if (recoveryStableWindow == null || recoveryStableWindow.compareTo(Duration.ofSeconds(60)) < 0
                || recoveryStableWindow.compareTo(Duration.ofSeconds(600)) > 0)
            throw new IllegalArgumentException("planner recovery stable window must be between 60s and 600s");
    }

    public PlannerSettings(String exe, String graph, String mode, Duration startupTimeout, Duration shutdownTimeout,
                           int maxInputBytes, int maxOutputBytes, int capacity) {
        this(exe, graph, mode, startupTimeout, shutdownTimeout, maxInputBytes, maxOutputBytes, capacity,
                Duration.ofSeconds(1), Duration.ofSeconds(60));
    }

    public static PlannerSettings defaults() {
        return new PlannerSettings("", "", "persistent", Duration.ofSeconds(10), Duration.ofSeconds(6), 65536, 1048576, 10);
    }

    public boolean persistent() { return mode.equals("persistent"); }

    private static void checkTimeout(Duration timeout) {
        if (timeout == null || timeout.compareTo(Duration.ofMillis(1)) < 0 || timeout.compareTo(Duration.ofSeconds(60)) > 0)
            throw new IllegalArgumentException("planner timeout must be between 1ms and 60s");
    }
}
