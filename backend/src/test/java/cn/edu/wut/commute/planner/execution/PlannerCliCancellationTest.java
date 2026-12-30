package cn.edu.wut.commute.planner.execution;

import cn.edu.wut.commute.planner.ExecutionChecks;
import java.io.IOException;
import java.nio.file.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import tools.jackson.databind.JsonNode;
import static org.junit.jupiter.api.Assertions.*;

class PlannerCliCancellationTest {
    @TempDir Path temporary;

    @Test void timeoutInterruptsVerificationButKeepsLeaseUntilTaskExit() throws Exception { interruption(false); }
    @Test void cancellationInterruptsOnlyItsOwnVerificationAndWaitsForTaskExit() throws Exception { interruption(true); }

    private void interruption(boolean cancel) throws Exception {
        Path program = temporary.resolve("planner");
        Files.writeString(program, "#!/bin/sh\ncat >/dev/null\nprintf '%s\\n' '{}'\n");
        assertTrue(program.toFile().setExecutable(true));
        var entered = new CountDownLatch(1);
        var interrupted = new CountDownLatch(1);
        var exit = new CountDownLatch(1);
        var count = new AtomicInteger();
        var checks = new ExecutionChecks<Integer>() {
            public void ready(JsonNode envelope) {}
            public Integer result(JsonNode response, JsonNode request) throws IOException {
                int ordinal = count.incrementAndGet();
                if (ordinal == 1) {
                    entered.countDown();
                    try { new CountDownLatch(1).await(); }
                    catch (InterruptedException expected) {
                        interrupted.countDown();
                        // A cancelled Future is not evidence that this task has exited.
                        try { exit.await(); } catch (InterruptedException repeated) { throw new IOException(repeated); }
                    }
                }
                assertFalse(Thread.currentThread().isInterrupted(), "No interrupt may leak into the next lease");
                return ordinal;
            }
        };
        try (var planner = new PlannerCli<>(program, temporary.resolve("graph"), false, () -> true, checks)) {
            var first = new FutureTask<>(() -> planner.run("{}".getBytes()));
            var caller = new Thread(first);
            caller.start();
            try {
                assertTrue(entered.await(2, TimeUnit.SECONDS));
                if (cancel) caller.interrupt();
                var failure = assertThrows(ExecutionException.class, () -> first.get(6, TimeUnit.SECONDS));
                if (cancel) assertInstanceOf(InterruptedException.class, failure.getCause());
                else assertInstanceOf(TimeoutException.class, failure.getCause());
                assertTrue(interrupted.await(1, TimeUnit.SECONDS), "Timeout/cancellation must interrupt checks.result");
                var second = new FutureTask<>(() -> planner.run("{}".getBytes()));
                new Thread(second).start();
                var quarantined = assertThrows(ExecutionException.class, () -> second.get(1, TimeUnit.SECONDS));
                assertInstanceOf(cn.edu.wut.commute.planner.PlannerTransport.UnavailableException.class, quarantined.getCause(),
                        "07B closes admission while the cancelled lease's task is still alive");
                var snapshot = planner.eventsAfter(0);
                assertEquals(1, count.get(), "Next lease cannot run before old task exits");
                assertEquals(0, snapshot.stream().filter(e -> e.action().equals("RELEASED")).count());
                assertEquals(1, snapshot.get(snapshot.size() - 1).executing());
                exit.countDown();
                PlannerBoundedHttpTest.awaitEvents(planner, "RELEASED", 1);
                assertEquals(2, planner.run("{}".getBytes()), "A fresh caller may run only after confirmed task exit");
                var released = PlannerBoundedHttpTest.awaitEvents(planner, "RELEASED", 2);
                assertEquals(0, released.get(1).occupied());
                assertEquals(2, released.stream().map(PlannerCli.ExecutionEvent::leaseId).distinct().count());
                assertEquals(3, planner.run("{}".getBytes()));
            } finally { exit.countDown(); caller.interrupt(); }
        }
    }
}
