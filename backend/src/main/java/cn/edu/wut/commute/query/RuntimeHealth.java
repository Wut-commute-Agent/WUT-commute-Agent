package cn.edu.wut.commute.query;

/** Read-only operational view. Reading it never plans, starts, or recovers a worker. */
@FunctionalInterface
public interface RuntimeHealth {
    Status status();

    record Status(boolean applicationLive, boolean dataReady, boolean plannerReady,
                  String graphVersion, String mode, String state, Long handshakeMs) {}
}
