package cn.edu.wut.commute.planner.execution;

import cn.edu.wut.commute.planner.*;
import java.io.IOException;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import org.junit.jupiter.api.io.TempDir;
import tools.jackson.databind.JsonNode;
import static org.junit.jupiter.api.Assertions.*;

class PlannerQueueTest {
    @TempDir Path temporary;
    private static final byte[] REQUEST = "{}".getBytes(java.nio.charset.StandardCharsets.UTF_8);
    private Path program() throws Exception {
        Path program = Files.createTempFile(temporary, "planner-", ".sh");
        Files.writeString(program, "#!/bin/sh\nprintf '%s\\n' '{\"graph_version\":\"test\"}'\nwhile IFS= read -r line; do echo sent >> '"
                + temporary.resolve("sent") + "'; printf '%s\\n' '{}'; done\n");
        assertTrue(program.toFile().setExecutable(true));
        return program;
    }
    private Path program(boolean persistent) throws Exception {
        if (persistent) return program();
        Path program = Files.createTempFile(temporary, "cli-", ".sh");
        Files.writeString(program, "#!/bin/sh\ncat >/dev/null\necho sent >> '"
                + temporary.resolve("sent") + "'\nprintf '%s\\n' '{}'\n");
        assertTrue(program.toFile().setExecutable(true));
        return program;
    }
    private static void ready(PlannerCli<?> planner) throws Exception {
        planner.start();
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(3);
        while (!planner.available() && System.nanoTime() < deadline) Thread.sleep(2);
        assertTrue(planner.available());
    }
    private static <T> FutureTask<T> call(Callable<T> body) {
        var task = new FutureTask<>(body);
        new Thread(task).start();
        return task;
    }
    private static ExecutionChecks<Integer> checks(AtomicInteger validated, CountDownLatch entered, CountDownLatch release) {
        return new ExecutionChecks<>() {
            public void ready(JsonNode envelope) {}
            public Integer result(JsonNode response, JsonNode request) throws IOException {
                int result = validated.incrementAndGet();
                if (result == 1) {
                    entered.countDown();
                    try { if (!release.await(8, TimeUnit.SECONDS)) throw new IOException("Barrier timed out"); }
                    catch (InterruptedException e) { Thread.currentThread().interrupt(); throw new IOException(e); }
                }
                return result;
            }
        };
    }
    private static List<PlannerCli.ExecutionEvent> events(PlannerCli<?> planner, String action, int count) throws Exception {
        return PlannerBoundedHttpTest.awaitEvents(planner, action, count);
    }

    @ParameterizedTest @ValueSource(booleans = {true, false})
    void closingEndsWaitersWithoutSendingAndAllowsTheActiveLeaseToFinishWithinItsWindow(boolean persistent) throws Exception {
        var entered = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        var validated = new AtomicInteger();
        try (var planner = new PlannerCli<>(program(persistent), temporary.resolve("graph"), persistent, () -> true, checks(validated, entered, release))) {
            ready(planner);
            var active = call(() -> planner.run(REQUEST));
            try {
                assertTrue(entered.await(2, TimeUnit.SECONDS));
                var waiter = call(() -> planner.run(REQUEST));
                events(planner, "ADMITTED", 2);
                var closed = call(() -> { planner.close(); return null; });
                var failure = assertThrows(ExecutionException.class, () -> waiter.get(1, TimeUnit.SECONDS));
                assertInstanceOf(PlannerTransport.UnavailableException.class, failure.getCause());
                assertEquals(1, events(planner, "RELEASED", 1).get(0).occupied());
                release.countDown();
                assertEquals(1, active.get(1, TimeUnit.SECONDS));
                closed.get(2, TimeUnit.SECONDS);
                assertEquals(PlannerCli.State.CLOSED, planner.status().state());
                assertEquals(1, Files.readAllLines(temporary.resolve("sent")).size());
                assertEquals(0, events(planner, "RELEASED", 2).get(1).occupied());
            } finally { release.countDown(); }
        }
    }

    @Test void failedVerificationEndsQueuedLeasesOnceAndNeverReplaysThemOnRecovery() throws Exception {
        var entered = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        var count = new AtomicInteger();
        var checks = new ExecutionChecks<Integer>() {
            public void ready(JsonNode envelope) {}
            public Integer result(JsonNode response, JsonNode request) throws IOException {
                int ordinal = count.incrementAndGet();
                if (ordinal == 1) {
                    entered.countDown();
                    try { release.await(); } catch (InterruptedException e) { throw new IOException(e); }
                    throw new IOException("Controlled invalid result");
                }
                return ordinal;
            }
        };
        try (var planner = new PlannerCli<>(program(), temporary.resolve("graph"), true, () -> true, checks)) {
            ready(planner);
            var first = call(() -> planner.run(REQUEST));
            try {
                assertTrue(entered.await(2, TimeUnit.SECONDS));
                var second = call(() -> planner.run(REQUEST));
                events(planner, "ADMITTED", 2);
                var third = call(() -> planner.run(REQUEST));
                events(planner, "ADMITTED", 3);
                release.countDown();
                for (var failed : List.of(first, second, third)) {
                    var error = assertThrows(ExecutionException.class, () -> failed.get(1, TimeUnit.SECONDS));
                    assertInstanceOf(IOException.class, error.getCause());
                }
                var released = events(planner, "RELEASED", 3);
                assertEquals(3, new HashSet<>(released.stream().map(PlannerCli.ExecutionEvent::leaseId).toList()).size());
                for (var event : planner.eventsAfter(0))
                    assertEquals(event.occupied(), event.waiting() + event.executing(), "Every event must be replayable: " + event);
                ready(planner);
                assertEquals(1, Files.readAllLines(temporary.resolve("sent")).size(), "Recovery must not replay queued work");
                assertEquals(2, planner.run(REQUEST), "Only a fresh caller may use the recovered worker");
                assertEquals(0, events(planner, "RELEASED", 4).get(3).occupied());
            } finally { release.countDown(); }
        }
    }

    @Test void dequeueCancellationAndCompletionRacesNeverDoubleFinishOrRelease() throws Exception {
        record Gate(CountDownLatch entered, CountDownLatch release) {}
        var gate = new AtomicReference<Gate>();
        var checks = new ExecutionChecks<Integer>() {
            public void ready(JsonNode envelope) {}
            public Integer result(JsonNode response, JsonNode request) throws IOException {
                if (request.path("leader").asBoolean()) {
                    Gate current = gate.get();
                    current.entered().countDown();
                    try { current.release().await(); }
                    catch (InterruptedException e) { throw new IOException(e); }
                }
                return 1;
            }
        };
        try (var planner = new PlannerCli<>(program(), temporary.resolve("graph"), true, () -> true, checks)) {
            ready(planner);
            for (int round = 0; round < 8; round++) {
                var current = new Gate(new CountDownLatch(1), new CountDownLatch(1));
                gate.set(current);
                var leader = call(() -> planner.run("{\"leader\":true}".getBytes(java.nio.charset.StandardCharsets.UTF_8)));
                try {
                    assertTrue(current.entered().await(2, TimeUnit.SECONDS));
                    var follower = new FutureTask<>(() -> planner.run(REQUEST));
                    Thread waiter = new Thread(follower);
                    waiter.start();
                    events(planner, "ADMITTED", (round + 1) * 2);
                    var race = new CyclicBarrier(3);
                    var completion = call(() -> { race.await(); current.release().countDown(); return null; });
                    var cancellation = call(() -> { race.await(); waiter.interrupt(); return null; });
                    race.await(1, TimeUnit.SECONDS);
                    completion.get(1, TimeUnit.SECONDS);
                    cancellation.get(1, TimeUnit.SECONDS);
                    assertEquals(1, leader.get(2, TimeUnit.SECONDS));
                    try { assertEquals(1, follower.get(2, TimeUnit.SECONDS)); }
                    catch (ExecutionException e) { assertInstanceOf(InterruptedException.class, e.getCause()); }
                    var released = events(planner, "RELEASED", (round + 1) * 2);
                    assertEquals((round + 1) * 2, new HashSet<>(released.stream().map(PlannerCli.ExecutionEvent::leaseId).toList()).size());
                    assertEquals((round + 1) * 2, events(planner, "FINISHED", (round + 1) * 2).size());
                    assertEquals(0, released.get(released.size() - 1).occupied());
                    ready(planner);
                } finally { current.release().countDown(); }
            }
        }
    }

    @Test void observationHistoryIsBoundedAndSequenceGapsRemainVisible() throws Exception {
        var checks = new ExecutionChecks<Integer>() {
            public void ready(JsonNode envelope) {}
            public Integer result(JsonNode response, JsonNode request) { return 1; }
        };
        try (var planner = new PlannerCli<>(program(), temporary.resolve("graph"), true, () -> true, checks)) {
            ready(planner);
            for (int i = 0; i < 80; i++) assertEquals(1, planner.run(REQUEST));
            var events = planner.eventsAfter(0);
            assertEquals(256, events.size());
            assertTrue(events.get(0).sequence() > 1, "Eviction must not restart event numbering");
            for (int i = 1; i < events.size(); i++) {
                assertEquals(events.get(i - 1).sequence() + 1, events.get(i).sequence());
                assertTrue(events.get(i).nanoTime() >= events.get(i - 1).nanoTime());
            }
            assertTrue(planner.eventsAfter(events.get(255).sequence()).isEmpty());
        }
    }

    @Test void newArrivalDuringHandoffCannotFillTheExecutionSlotWithAnotherWaiter() throws Exception {
        var entered = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        var defaults = PlannerSettings.defaults();
        var twoSeats = new PlannerSettings("", "", "persistent", defaults.startupTimeout(),
                defaults.shutdownTimeout(), 65536, 1048576, 2);
        try (var planner = new PlannerCli<>(program(), temporary.resolve("graph"), twoSeats,
                () -> true, checks(new AtomicInteger(), entered, release))) {
            ready(planner);
            var returningCaller = call(() -> {
                int first = planner.run(REQUEST);
                int next = planner.run(REQUEST); // Re-enter immediately, racing the awakened FIFO head.
                assertEquals(1, first);
                return next;
            });
            try {
                assertTrue(entered.await(2, TimeUnit.SECONDS));
                var queued = call(() -> planner.run(REQUEST));
                events(planner, "ADMITTED", 2);
                release.countDown();
                assertEquals(2, queued.get(3, TimeUnit.SECONDS));
                assertEquals(3, returningCaller.get(3, TimeUnit.SECONDS));
                var headStart = events(planner, "STARTED", 3).get(1);
                var thirdAdmission = events(planner, "ADMITTED", 3).get(2);
                assertTrue(headStart.sequence() < thirdAdmission.sequence());
                for (var event : planner.eventsAfter(0)) assertTrue(event.waiting() <= 1, event.toString());
            } finally { release.countDown(); }
        }
    }

    @Test void anOlderBudgetCanExpireInQueueWithoutSendingOrInterruptingTheActiveLease() throws Exception {
        var captured = new CountDownLatch(1);
        var admitOlder = new CountDownLatch(1);
        var firstSample = new AtomicBoolean(true);
        java.util.function.LongSupplier clock = () -> {
            long now = System.nanoTime();
            if (firstSample.compareAndSet(true, false)) {
                captured.countDown();
                try { assertTrue(admitOlder.await(3, TimeUnit.SECONDS)); }
                catch (InterruptedException e) { throw new AssertionError(e); }
            }
            return now;
        };
        var entered = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        var validated = new AtomicInteger();
        var timer = Executors.newSingleThreadScheduledExecutor();
        try (var planner = new PlannerCli<>(program(), temporary.resolve("graph"), PlannerSettings.defaults(),
                () -> true, checks(validated, entered, release), clock)) {
            ready(planner);
            var older = call(() -> planner.run(REQUEST));
            try {
                assertTrue(captured.await(1, TimeUnit.SECONDS));
                // Model a caller preempted after its monotonic budget sample but before admission.
                var active = timer.schedule(() -> planner.run(REQUEST), 1000, TimeUnit.MILLISECONDS);
                assertTrue(entered.await(2, TimeUnit.SECONDS));
                admitOlder.countDown();
                events(planner, "ADMITTED", 2);
                var failure = assertThrows(ExecutionException.class, () -> older.get(4500, TimeUnit.MILLISECONDS));
                assertInstanceOf(TimeoutException.class, failure.getCause());
                var expired = events(planner, "RELEASED", 1).get(0);
                assertEquals("timeout", expired.outcome());
                assertEquals(1, expired.occupied());
                assertEquals(1, expired.executing());
                assertEquals(1, validated.get(), "Expired queued request must not reach result policy");
                assertEquals(1, Files.readAllLines(temporary.resolve("sent")).size(), "Expired waiter must never write stdin");
                assertEquals(1, events(planner, "STARTED", 1).size());
                assertEquals(1, planner.metrics().outcomes().get("timeout"));
                assertEquals(1, planner.metrics().queue().samples());
                assertEquals(0, planner.metrics().execution().samples());
                release.countDown();
                assertEquals(1, active.get(700, TimeUnit.MILLISECONDS));
                assertTrue(planner.available(), "A queue timeout must not retire another lease's worker");
                assertEquals(0, events(planner, "RELEASED", 2).get(1).occupied());
            } finally { admitOlder.countDown(); release.countDown(); }
        } finally { timer.shutdownNow(); }
    }

    @Test void timeSpentWaitingCannotBeRegrantedToResultVerification() throws Exception {
        var firstEntered = new CountDownLatch(1);
        var releaseFirst = new CountDownLatch(1);
        var secondEntered = new CountDownLatch(1);
        var releaseSecond = new CountDownLatch(1);
        var validated = new AtomicInteger();
        var checks = new ExecutionChecks<Integer>() {
            public void ready(JsonNode envelope) {}
            public Integer result(JsonNode response, JsonNode request) throws IOException {
                int ordinal = validated.incrementAndGet();
                var entered = ordinal == 1 ? firstEntered : secondEntered;
                var release = ordinal == 1 ? releaseFirst : releaseSecond;
                entered.countDown();
                try { release.await(); }
                catch (InterruptedException e) { Thread.currentThread().interrupt(); throw new IOException(e); }
                return ordinal;
            }
        };
        var timer = Executors.newSingleThreadScheduledExecutor();
        try (var planner = new PlannerCli<>(program(), temporary.resolve("graph"), true, () -> true, checks)) {
            ready(planner);
            var first = call(() -> planner.run(REQUEST));
            assertTrue(firstEntered.await(2, TimeUnit.SECONDS));
            long started = System.nanoTime();
            var second = call(() -> planner.run(REQUEST));
            events(planner, "ADMITTED", 2);
            timer.schedule(releaseFirst::countDown, 3500, TimeUnit.MILLISECONDS);
            assertEquals(1, first.get(4, TimeUnit.SECONDS));
            assertTrue(secondEntered.await(1, TimeUnit.SECONDS));
            var failure = assertThrows(ExecutionException.class, () -> second.get(2300, TimeUnit.MILLISECONDS));
            assertInstanceOf(TimeoutException.class, failure.getCause());
            assertTrue(System.nanoTime() - started < TimeUnit.MILLISECONDS.toNanos(5800));
            var released = events(planner, "RELEASED", 2);
            assertEquals("timeout", released.get(1).outcome());
            assertEquals(0, released.get(1).occupied());
            assertEquals(1, planner.metrics().outcomes().get("timeout"));
            assertEquals(2, planner.metrics().queue().samples());
            assertEquals(2, planner.metrics().execution().samples());
        } finally { releaseFirst.countDown(); releaseSecond.countDown(); timer.shutdownNow(); }
    }

    @ParameterizedTest @ValueSource(booleans = {true, false})
    void cancelledWaiterNeverSendsOrKillsActiveLeaseAndReleasesExactlyOnce(boolean persistent) throws Exception {
        var validated = new AtomicInteger();
        var entered = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        try (var planner = new PlannerCli<>(program(persistent), temporary.resolve("graph"), persistent, () -> true, checks(validated, entered, release))) {
            ready(planner);
            var first = call(() -> planner.run(REQUEST));
            try {
                assertTrue(entered.await(2, TimeUnit.SECONDS));
                var cancelled = new FutureTask<>(() -> planner.run(REQUEST));
                Thread waiter = new Thread(cancelled);
                waiter.start();
                events(planner, "ADMITTED", 2);
                waiter.interrupt();
                var failure = assertThrows(ExecutionException.class, () -> cancelled.get(1, TimeUnit.SECONDS));
                assertInstanceOf(InterruptedException.class, failure.getCause());
                var released = events(planner, "RELEASED", 1);
                assertEquals("cancelled", released.get(0).outcome());
                assertEquals(1, released.get(0).occupied());
                assertEquals(1, released.get(0).executing());
                assertEquals(1, validated.get());
                var third = call(() -> planner.run(REQUEST));
                events(planner, "ADMITTED", 3);
                release.countDown();
                assertEquals(1, first.get(2, TimeUnit.SECONDS));
                assertEquals(2, third.get(2, TimeUnit.SECONDS));
                var allReleased = events(planner, "RELEASED", 3);
                assertEquals(3, new HashSet<>(allReleased.stream().map(PlannerCli.ExecutionEvent::leaseId).toList()).size());
                assertEquals(0, allReleased.get(2).occupied());
                assertTrue(planner.available(), "Cancelling only a waiter must preserve the worker");
                assertEquals(3, planner.metrics().requests());
                assertEquals(1, planner.metrics().outcomes().get("cancelled"));
                assertEquals(2, planner.metrics().outcomes().get("success"));
                assertEquals(3, planner.metrics().queue().samples());
                assertEquals(2, planner.metrics().execution().samples());
                assertEquals(0, planner.metrics().rejections());
            } finally { release.countDown(); }
        }
    }
}
