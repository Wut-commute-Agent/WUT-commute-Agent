package cn.edu.wut.commute;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import cn.edu.wut.commute.planner.*;
import cn.edu.wut.commute.planner.execution.PlannerCli;
import cn.edu.wut.commute.query.PlanningResult;
import tools.jackson.databind.JsonNode;
import static org.junit.jupiter.api.Assertions.*;

/** Observable external worker identity/request log plus the public execution policy seam. */
class PlannerExecutionTrustTest {
    @TempDir Path temporary;
    private static final byte[] REQUEST = "{\"origin\":{\"node_id\":\"a\"},\"destination\":{\"node_id\":\"b\"},\"time\":{\"mode\":\"depart_now\",\"value\":null}}".getBytes(java.nio.charset.StandardCharsets.UTF_8);
    private Path program(Path requests) throws Exception {
        Path program = temporary.resolve("serve");
        Files.writeString(program, "#!/bin/sh\nprintf '%s\\n' '{\"ready\":true,\"schema_version\":\"0.2\",\"graph_version\":\"test\"}'\n"
                + "while IFS= read -r line; do echo $$ >> '" + requests + "'; printf '%s\\n' '{\"schema_version\":\"0.2\",\"status\":\"NO_ROUTE\",\"error\":{\"code\":\"NO_EDGE\"}}'; done\n");
        assertTrue(program.toFile().setExecutable(true));
        return program;
    }
    private static void await(CountDownLatch latch) throws java.io.IOException {
        try { if (!latch.await(8, TimeUnit.SECONDS)) throw new java.io.IOException("Test barrier not released"); }
        catch (InterruptedException e) { Thread.currentThread().interrupt(); throw new java.io.IOException("Test interrupted"); }
    }
    private static void awaitReady(PlannerCli<?> planner) throws Exception {
        long until = System.nanoTime() + TimeUnit.SECONDS.toNanos(12);
        while (!planner.available() && System.nanoTime() < until) Thread.sleep(25);
        assertTrue(planner.available(), "Planner must become ready within 12 seconds");
    }
    private static void queued(Thread thread) throws Exception {
        long until = System.nanoTime() + TimeUnit.SECONDS.toNanos(2);
        while (System.nanoTime() < until) {
            if (thread.getState() == Thread.State.TIMED_WAITING || thread.getState() == Thread.State.WAITING) return;
            Thread.sleep(5);
        }
        fail("Second caller did not reach the execution queue");
    }
    private static void blockUntilReleased(CountDownLatch entered, CountDownLatch release) {
        entered.countDown();
        boolean interrupted = false;
        while (true) {
            try { release.await(); break; }
            catch (InterruptedException e) { interrupted = true; }
        }
        if (interrupted) Thread.currentThread().interrupt();
    }

    @Test void blockedPreSendSnapshotCannotExceedBudgetOrSendToExistingWorker() throws Exception {
        blockedPreSendCannotExceedBudgetOrSend(true);
    }

    @Test void blockedReadyCheckDoesNotBlockStartupOrSendToNewWorker() throws Exception {
        blockedPreSendCannotExceedBudgetOrSend(false);
    }

    private void blockedPreSendCannotExceedBudgetOrSend(boolean existingWorker) throws Exception {
        Path requests = temporary.resolve("blocked-requests");
        Path identity = temporary.resolve("worker-pid");
        Path executable = program(requests);
        Files.writeString(executable, Files.readString(executable).replace("#!/bin/sh\n",
                "#!/bin/sh\necho $$ > '" + identity + "'\n"));
        var entered = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        var blockSnapshot = new AtomicBoolean(false);
        var validator = new PlannerResultValidator("test");
        var checks = new ExecutionChecks<PlanningResult>() {
            public void ready(JsonNode ready) throws java.io.IOException {
                validator.ready(ready);
                if (!existingWorker) blockUntilReleased(entered, release);
            }
            public PlanningResult result(JsonNode response, JsonNode request) throws java.io.IOException {
                return validator.result(response, request);
            }
        };
        try (var planner = new PlannerCli<>(executable, temporary.resolve("graph"), true, () -> {
            if (blockSnapshot.compareAndSet(true, false)) blockUntilReleased(entered, release);
            return true;
        }, checks)) {
            var startup = new FutureTask<Void>(() -> { planner.start(); return null; });
            Thread startupThread = new Thread(startup, "planner-startup");
            startupThread.setDaemon(true);
            startupThread.start();
            try { startup.get(2, TimeUnit.SECONDS); }
            catch (TimeoutException e) {
                release.countDown();
                fail("Startup must be bounded independently of the ready check");
            }
            if (!existingWorker) {
                try {
                    assertTrue(entered.await(2, TimeUnit.SECONDS), "Startup ready check must be entered");
                    long started = System.nanoTime();
                    assertThrows(PlannerTransport.UnavailableException.class, () -> planner.run(REQUEST));
                    assertTrue(System.nanoTime() - started < TimeUnit.SECONDS.toNanos(2), "Starting must reject promptly");
                    assertFalse(Files.exists(requests), "Starting must not send stdin");
                } finally { release.countDown(); }
                awaitReady(planner);
                assertInstanceOf(PlanningResult.NoRoute.class, planner.run(REQUEST));
                assertEquals(1, Files.readAllLines(requests).size());
                return;
            }
            awaitReady(planner);
            assertInstanceOf(PlanningResult.NoRoute.class, planner.run(REQUEST));
            blockSnapshot.set(true);
            var task = new FutureTask<PlanningResult>(() -> planner.run(REQUEST));
            Thread caller = new Thread(task, "blocked-pre-send-query");
            long started = System.nanoTime();
            caller.start();
            ProcessHandle oldWorker = null;
            try {
                assertTrue(entered.await(2, TimeUnit.SECONDS), "Controlled check must be entered");
                oldWorker = ProcessHandle.of(Long.parseLong(Files.readString(identity).strip())).orElseThrow();
                var failure = assertThrows(ExecutionException.class,
                        () -> task.get(Math.max(1, TimeUnit.MILLISECONDS.toNanos(5800)
                                - (System.nanoTime() - started)), TimeUnit.NANOSECONDS),
                        "A blocked pre-send check must not extend the five-second caller budget");
                assertInstanceOf(TimeoutException.class, failure.getCause());
            } finally {
                release.countDown();
                caller.join(3000);
                planner.close();
                if (oldWorker != null) oldWorker.onExit().get(3, TimeUnit.SECONDS);
            }
            assertEquals(existingWorker ? 1 : 0,
                    Files.exists(requests) ? Files.readAllLines(requests).size() : 0,
                    "An expired request must never reach stdin, even after the blocked check returns");
        }
    }

    @Test void finalSnapshotVerificationConsumesTheSameResidentBudget() throws Exception {
        Path requests = temporary.resolve("budget-requests");
        var validated = new AtomicBoolean(false);
        var delayed = new AtomicBoolean(false);
        var validator = new PlannerResultValidator("test");
        var checks = new ExecutionChecks<PlanningResult>() {
            public void ready(JsonNode ready) throws java.io.IOException { validator.ready(ready); }
            public PlanningResult result(JsonNode response, JsonNode request) throws java.io.IOException {
                var result = validator.result(response, request);
                validated.set(true);
                return result;
            }
        };
        try (var planner = new PlannerCli<>(program(requests), temporary.resolve("graph"), true, () -> {
            if (validated.get() && delayed.compareAndSet(false, true)) {
                try { Thread.sleep(6500); }
                catch (InterruptedException e) { Thread.currentThread().interrupt(); }
            }
            return true;
        }, checks)) {
            planner.start();
            awaitReady(planner);
            long started = System.nanoTime();
            assertThrows(TimeoutException.class, () -> planner.run(REQUEST), "Final snapshot verification cannot silently exceed the budget");
            assertTrue(System.nanoTime() - started < TimeUnit.MILLISECONDS.toNanos(5800), "Budget must bound the wait, not only reject a late result");
            awaitReady(planner);
            assertInstanceOf(PlanningResult.NoRoute.class, planner.run(REQUEST));
            var pids = Files.readAllLines(requests);
            assertEquals(2, pids.size());
            assertNotEquals(pids.get(0), pids.get(1), "An over-budget result quarantines the worker");
        }
    }

    @Test void failedFinalSnapshotCheckCannotSendQueuedRequestToAnUntrustedWorker() throws Exception {
        Path requests = temporary.resolve("requests");
        var finalEntered = new CountDownLatch(1);
        var releaseFinal = new CountDownLatch(1);
        var firstValidated = new AtomicReference<Thread>();
        var first = new AtomicBoolean(true);
        var validator = new PlannerResultValidator("test");
        var checks = new ExecutionChecks<PlanningResult>() {
            public void ready(JsonNode ready) throws java.io.IOException { validator.ready(ready); }
            public PlanningResult result(JsonNode response, JsonNode request) throws java.io.IOException {
                var result = validator.result(response, request);
                if (first.getAndSet(false)) firstValidated.set(Thread.currentThread());
                return result;
            }
        };
        try (var planner = new PlannerCli<>(program(requests), temporary.resolve("graph"), true, () -> {
            if (firstValidated.get() == Thread.currentThread()) {
                finalEntered.countDown();
                try { await(releaseFinal); } catch (java.io.IOException e) { throw new IllegalStateException(e); }
                return false; // Only this request loses its snapshot; the next uses a valid snapshot.
            }
            return true;
        }, checks)) {
            planner.start();
            awaitReady(planner);
            var firstTask = new FutureTask<PlanningResult>(() -> planner.run(REQUEST));
            Thread firstThread = new Thread(firstTask, "first-trust-query");
            firstThread.start();
            try {
                assertTrue(finalEntered.await(2, TimeUnit.SECONDS), "Snapshot must be rechecked after protocol validation");
                var secondTask = new FutureTask<PlanningResult>(() -> planner.run(REQUEST));
                Thread secondThread = new Thread(secondTask, "queued-trust-query");
                secondThread.start();
                queued(secondThread);
                assertEquals(1, Files.readAllLines(requests).size(), "Lock must cover final snapshot verification");
                releaseFinal.countDown();
                var failed = assertThrows(ExecutionException.class, () -> firstTask.get(3, TimeUnit.SECONDS));
                assertInstanceOf(PlannerTransport.UnavailableException.class, failed.getCause());
                var secondFailure = assertThrows(ExecutionException.class, () -> secondTask.get(3, TimeUnit.SECONDS));
                assertInstanceOf(PlannerTransport.UnavailableException.class, secondFailure.getCause());
                var beforeRecovery = Files.readAllLines(requests);
                assertEquals(1, beforeRecovery.size(), "Queued query must not be sent or replayed");
                var oldWorker = ProcessHandle.of(Long.parseLong(beforeRecovery.get(0)));
                if (oldWorker.isPresent()) oldWorker.get().onExit().get(3, TimeUnit.SECONDS);
                assertFalse(ProcessHandle.of(Long.parseLong(beforeRecovery.get(0))).map(ProcessHandle::isAlive).orElse(false),
                        "Confirm old-worker exit before testing replacement reuse");
                awaitReady(planner);
                assertInstanceOf(PlanningResult.NoRoute.class, planner.run(REQUEST));
                var pids = Files.readAllLines(requests);
                assertEquals(2, pids.size());
                assertNotEquals(pids.get(0), pids.get(1), "A new explicit query must use a new worker");
                assertInstanceOf(PlanningResult.NoRoute.class, planner.run(REQUEST));
                assertEquals(pids.get(1), Files.readAllLines(requests).get(2), "Old-worker cleanup must not kill its replacement");
            } finally { releaseFinal.countDown(); firstThread.join(3000); }
        }
    }
}
