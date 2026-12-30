package cn.edu.wut.commute.planner.execution;

import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.Map;

/** Local aggregate only: fixed categories and three bounded recent-duration windows. */
final class PlannerExecutionMetrics {
    static final int WINDOW = 4096;
    private final Map<String, Long> outcomes = new LinkedHashMap<>();
    private final Durations queue = new Durations();
    private final Durations execution = new Durations();
    private final Durations total = new Durations();
    private long requests, rejections, crashes, restartAttempts, startupAttempts;
    private Resources resources = new Resources(0, null, null, 0, 0, null);

    synchronized void starting() {
        if (startupAttempts > 0) restartAttempts = increment(restartAttempts);
        startupAttempts = increment(startupAttempts);
    }
    synchronized void crashed() { crashes = increment(crashes); }
    synchronized void resources(PlannerResourceSampler.Sample sample) {
        resources = new Resources(increment(resources.samples()), sample.processes(), sample.rssBytes(),
                Math.max(resources.peakProcesses(), sample.processes() == null ? 0 : sample.processes()),
                Math.max(resources.peakRssBytes(), sample.rssBytes() == null ? 0 : sample.rssBytes()), System.nanoTime());
    }
    private int occupied, waiting, executing, peakOccupied, peakWaiting, peakExecuting;
    private String graphVersion = "unmeasured", schemaVersion = "unmeasured";

    synchronized void occupancy(int occupied, int waiting, int executing) {
        this.occupied = occupied;
        this.waiting = waiting;
        this.executing = executing;
        peakOccupied = Math.max(peakOccupied, occupied);
        peakWaiting = Math.max(peakWaiting, waiting);
        peakExecuting = Math.max(peakExecuting, executing);
    }

    synchronized void versions(String graph, String schema) {
        graphVersion = safeVersion(graph);
        schemaVersion = safeVersion(schema);
    }

    private static String safeVersion(String value) {
        return value != null && value.matches("[A-Za-z0-9._-]{1,64}") ? value : "unmeasured";
    }

    PlannerExecutionMetrics() {
        for (String outcome : new String[]{"success", "busy", "unavailable", "timeout", "cancelled", "invalid_response"})
            outcomes.put(outcome, 0L);
    }

    synchronized void completed(String outcome, long queuedNanos, Long executionNanos, long totalNanos) {
        count(outcome, totalNanos);
        queue.add(queuedNanos);
        if (executionNanos != null) execution.add(executionNanos);
    }

    synchronized void rejected(String outcome, long totalNanos) {
        count(outcome, totalNanos);
        rejections = increment(rejections);
    }

    private void count(String outcome, long totalNanos) {
        if (!outcomes.containsKey(outcome)) throw new IllegalArgumentException("Invalid execution category");
        outcomes.computeIfPresent(outcome, (key, value) -> increment(value));
        requests = increment(requests);
        total.add(totalNanos);
    }

    synchronized Snapshot snapshot() {
        return new Snapshot(requests, Map.copyOf(outcomes), queue.snapshot(), execution.snapshot(), total.snapshot(), null,
                occupied, waiting, executing, peakOccupied, peakWaiting, peakExecuting, graphVersion, schemaVersion,
                rejections, crashes, restartAttempts, resources);
    }

    private static long increment(long value) { return value == Long.MAX_VALUE ? value : value + 1; }
    record Timing(long samples, int retained, Long p95Nanos) {}
    record Resources(long samples, Integer processes, Long rssBytes, int peakProcesses, long peakRssBytes, Long sampledAtNanos) {}
    record Snapshot(long requests, Map<String, Long> outcomes, Timing queue, Timing execution, Timing total,
                    Long algorithmNanos, int occupied, int waiting, int executing,
                    int peakOccupied, int peakWaiting, int peakExecuting, String graphVersion, String schemaVersion,
                    long rejections, long crashes, long restartAttempts, Resources resources) {}

    private static final class Durations {
        private final long[] values = new long[WINDOW];
        private long samples;
        private int cursor;
        private int retained;
        void add(long nanos) {
            values[cursor] = Math.max(0, nanos);
            cursor = (cursor + 1) % WINDOW;
            retained = Math.min(WINDOW, retained + 1);
            samples = increment(samples);
        }
        Timing snapshot() {
            long[] sorted = Arrays.copyOf(values, retained);
            Arrays.sort(sorted);
            return new Timing(samples, retained, retained == 0 ? null : sorted[(int) Math.ceil(retained * .95) - 1]);
        }
    }
}
