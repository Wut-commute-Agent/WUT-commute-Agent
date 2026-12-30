package cn.edu.wut.commute.planner.execution;

import cn.edu.wut.commute.planner.ExecutionChecks;
import cn.edu.wut.commute.planner.PlannerTransport;
import java.nio.file.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import tools.jackson.databind.JsonNode;
import static org.junit.jupiter.api.Assertions.*;

class PlannerMetricsIntegrationTest {
    @TempDir Path temporary;

    @Test void measuredMetricsFollowAdmissionHandoffAndCompletionNotResourceRelease() throws Exception {
        Path program = temporary.resolve("worker.sh");
        Files.writeString(program, "#!/bin/sh\nprintf '%s\\n' '{\"schema_version\":\"0.2\",\"graph_version\":\"fixture-v1\"}'\nwhile IFS= read -r line; do printf '%s\\n' '{}'; done\n");
        assertTrue(program.toFile().setExecutable(true));
        var clock = new AtomicLong();
        var entered = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        var count = new AtomicInteger();
        var checks = new ExecutionChecks<Integer>() {
            public void ready(JsonNode value) {}
            public Integer result(JsonNode response, JsonNode request) throws java.io.IOException {
                if (count.incrementAndGet() == 1) {
                    entered.countDown();
                    try { release.await(); } catch (InterruptedException e) { throw new java.io.IOException(e); }
                } else clock.set(180);
                return 1;
            }
        };
        try (var planner = new PlannerCli<>(program, temporary.resolve("graph"), PlannerSettings.defaults(), () -> true, checks, clock::get)) {
            assertThrows(PlannerTransport.UnavailableException.class, () -> planner.run("{}".getBytes()));
            assertEquals("unavailable", planner.eventsAfter(0).get(0).outcome());
            assertEquals(0, planner.eventsAfter(0).get(0).leaseId());
            planner.start();
            awaitReady(planner);
            var callers = Executors.newFixedThreadPool(2);
            try {
                var first = callers.submit(() -> planner.run("{}".getBytes()));
                assertTrue(entered.await(2, TimeUnit.SECONDS));
                clock.set(20);
                var second = callers.submit(() -> planner.run("{}".getBytes()));
                PlannerBoundedHttpTest.awaitEvents(planner, "ADMITTED", 2);
                var occupied = planner.metrics();
                assertEquals(2, occupied.occupied());
                assertEquals(1, occupied.waiting());
                assertEquals(1, occupied.executing());
                clock.set(100);
                release.countDown();
                first.get(2, TimeUnit.SECONDS);
                second.get(2, TimeUnit.SECONDS);
                var snapshot = planner.metrics();
                assertEquals(3, snapshot.requests());
                assertEquals(2, snapshot.outcomes().get("success"));
                assertEquals(1, snapshot.outcomes().get("unavailable"));
                assertEquals(80, snapshot.queue().p95Nanos());
                assertEquals(100, snapshot.execution().p95Nanos());
                assertEquals(160, snapshot.total().p95Nanos());
                assertNull(snapshot.algorithmNanos());
                assertEquals(0, snapshot.occupied());
                assertEquals(2, snapshot.peakOccupied());
                assertEquals("fixture-v1", snapshot.graphVersion());
                assertEquals("0.2", snapshot.schemaVersion());
                assertEquals(1, planner.eventsAfter(0).stream().filter(e -> e.action().equals("ADMITTED")).findFirst().orElseThrow().leaseId());
            } finally { release.countDown(); callers.shutdownNow(); }
        }
    }

    @Test void cliNonzeroExitIsCountedEvenWhenStdoutIsNotParseable() throws Exception {
        Path program = temporary.resolve("invalid-exit.sh");
        Files.writeString(program, "#!/bin/sh\ncat >/dev/null\nprintf '%s\\n' 'PRIVATE-INVALID-RESPONSE'\nexit 17\n");
        assertTrue(program.toFile().setExecutable(true));
        var checks = new ExecutionChecks<Integer>() {
            public void ready(JsonNode value) {}
            public Integer result(JsonNode response, JsonNode request) { fail("Invalid JSON cannot reach result checks"); return 0; }
        };
        try (var planner = new PlannerCli<>(program, temporary.resolve("graph"), false, () -> true, checks)) {
            planner.start();
            assertThrows(java.io.IOException.class, () -> planner.run("{}".getBytes()));
            assertEquals(1, planner.metrics().crashes());
            assertEquals(1, planner.metrics().outcomes().get("invalid_response"));
            assertEquals(0, planner.metrics().restartAttempts(), "One-shot invocations are not persistent restarts");
        }
    }

    @Test void idleCrashIsObservedSeparatelyFromAdmissionRejectionAndRecoveryAttempt() throws Exception {
        Path program = temporary.resolve("crashing.sh");
        Path marker = temporary.resolve("started");
        Files.writeString(program, "#!/bin/sh\nprintf '%s\\n' '{\"graph_version\":\"fixture\"}'\necho $$ >> '" + marker + "'\nwhile IFS= read -r line; do printf '%s\\n' '{}'; done\n");
        assertTrue(program.toFile().setExecutable(true));
        var checks = new ExecutionChecks<Integer>() {
            public void ready(JsonNode value) {}
            public Integer result(JsonNode response, JsonNode request) { return 1; }
        };
        try (var planner = new PlannerCli<>(program, temporary.resolve("graph"), true, () -> true, checks)) {
            planner.start();
            awaitReady(planner);
            long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(3);
            while (!Integer.valueOf(1).equals(planner.metrics().resources().processes()) && System.nanoTime() < deadline) Thread.sleep(5);
            var sampled = planner.metrics().resources();
            assertEquals(1, sampled.processes());
            assertTrue(sampled.rssBytes() > 0);
            assertTrue(sampled.peakRssBytes() >= sampled.rssBytes());
            assertTrue(sampled.samples() > 0);
            long pid = Long.parseLong(Files.readAllLines(marker).get(0));
            ProcessHandle.of(pid).orElseThrow().destroyForcibly();
            deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(3);
            while (planner.metrics().crashes() == 0 && System.nanoTime() < deadline) Thread.sleep(2);
            assertEquals(1, planner.metrics().crashes());
            assertThrows(PlannerTransport.UnavailableException.class, () -> planner.run("{}".getBytes()));
            assertEquals(0, planner.eventsAfter(0).get(0).leaseId());
            assertEquals(1, planner.metrics().outcomes().get("unavailable"));
            awaitReady(planner);
            assertEquals(1, planner.metrics().restartAttempts());
            assertEquals(1, planner.run("{}".getBytes()));
            planner.close();
            assertEquals(0, planner.metrics().resources().processes());
            assertEquals(0, planner.metrics().resources().rssBytes());
            assertEquals(1, planner.metrics().crashes(), "Intentional shutdown is not a crash");
        }
    }

    @Test void slowSamplingCannotBlockAdmissionOrRealRecoveryAndCannotOutliveConfirmedClose() throws Exception {
        Path program = temporary.resolve("sample-worker.sh");
        Path marker = temporary.resolve("sample-pids");
        Files.writeString(program, "#!/bin/sh\necho $$ >> '" + marker + "'\nprintf '%s\\n' '{\"graph_version\":\"fixture\"}'\nwhile IFS= read -r line; do printf '%s\\n' '{}'; done\n");
        assertTrue(program.toFile().setExecutable(true));
        var entered = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        var samplingThread = new AtomicReference<Thread>();
        var samples = new AtomicInteger();
        var checks = new ExecutionChecks<Integer>() {
            public void ready(JsonNode value) {}
            public Integer result(JsonNode response, JsonNode request) { return 1; }
        };
        var defaults = PlannerSettings.defaults();
        var settings = new PlannerSettings("", "", "persistent", defaults.startupTimeout(),
                java.time.Duration.ofMillis(150), 65536, 1048576, 10);
        var planner = new PlannerCli<>(program, temporary.resolve("graph"), settings, () -> true, checks,
                System::nanoTime, null, PlannerProcessGroup::probeExecutable, roots -> {
                    samples.incrementAndGet();
                    samplingThread.set(Thread.currentThread());
                    entered.countDown();
                    while (true) {
                        try { release.await(); break; } catch (InterruptedException ignored) { }
                    }
                    return new PlannerResourceSampler.Sample(99, 999L);
                });
        var callers = Executors.newSingleThreadExecutor();
        try {
            planner.start();
            assertTrue(entered.await(2, TimeUnit.SECONDS));
            awaitReady(planner);
            assertEquals(1, callers.submit(() -> planner.run("{}".getBytes())).get(1, TimeUnit.SECONDS));
            long oldPid = Long.parseLong(Files.readAllLines(marker).get(0));
            ProcessHandle.of(oldPid).orElseThrow().destroyForcibly();
            long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(3);
            while (planner.metrics().restartAttempts() == 0 && System.nanoTime() < deadline) Thread.sleep(2);
            awaitReady(planner);
            assertEquals(1, planner.metrics().crashes());
            assertEquals(1, planner.metrics().restartAttempts());
            assertEquals(2, Files.readAllLines(marker).size());
            assertEquals(1, callers.submit(() -> planner.run("{}".getBytes())).get(1, TimeUnit.SECONDS));
            assertEquals(1, samples.get(), "Slow samples cannot accumulate or run concurrently");
            long started = System.nanoTime();
            planner.close();
            assertTrue(System.nanoTime() - started < TimeUnit.SECONDS.toNanos(1));
            assertEquals(PlannerCli.State.CLOSING, planner.status().state(), "Blocked observation has not exited");
            release.countDown();
            deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(2);
            while ((planner.status().state() != PlannerCli.State.CLOSED || samplingThread.get().isAlive())
                    && System.nanoTime() < deadline) Thread.sleep(2);
            assertEquals(PlannerCli.State.CLOSED, planner.status().state());
            assertFalse(samplingThread.get().isAlive());
            assertEquals(0, planner.metrics().resources().processes());
            assertEquals(0, planner.metrics().resources().rssBytes());
            assertEquals(1, samples.get(), "Shutdown cannot schedule a replacement sample");
            planner.start();
            planner.close();
            assertEquals(0, planner.metrics().resources().processes());
        } finally {
            release.countDown();
            callers.shutdownNow();
            planner.close();
        }
    }

    static void awaitReady(PlannerCli<?> planner) throws Exception {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(3);
        while (!planner.available() && System.nanoTime() < deadline) Thread.sleep(2);
        assertTrue(planner.available());
    }
}
