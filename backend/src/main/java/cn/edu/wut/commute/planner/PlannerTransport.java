package cn.edu.wut.commute.planner;

import java.io.IOException;
import java.util.concurrent.TimeoutException;

/** Execution capability owned by the protocol adapter, not its process implementation. */
public interface PlannerTransport<T> extends AutoCloseable {
    boolean available();
    /** Returns only after response policy, final snapshot verification and budget checks,
     * while still holding any worker lease. A failed lease is quarantined before reuse. */
    T run(byte[] request) throws IOException, InterruptedException, TimeoutException;
    void close();
    enum Unavailability { GENERAL, PREPARING, RECOVERING }
    final class UnavailableException extends IOException {
        private final Unavailability reason;
        public UnavailableException() { this(Unavailability.GENERAL); }
        public UnavailableException(Unavailability reason) { this.reason = java.util.Objects.requireNonNull(reason); }
        public Unavailability reason() { return reason; }
    }
    final class BusyException extends IOException {}
}
