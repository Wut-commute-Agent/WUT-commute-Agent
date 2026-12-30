package cn.edu.wut.commute.planner.execution;

import cn.edu.wut.commute.planner.ExecutionChecks;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.function.BooleanSupplier;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import tools.jackson.databind.JsonNode;
import static org.junit.jupiter.api.Assertions.*;

class PlannerRecoveryTest {
    @TempDir Path temporary;
    private static final byte[] REQUEST = "{}".getBytes(StandardCharsets.UTF_8);
    private static final ExecutionChecks<Integer> CHECKS = new ExecutionChecks<>() {
        public void ready(JsonNode envelope) {}
        public Integer result(JsonNode response, JsonNode request) throws IOException {
            if (!response.path("ok").asBoolean()) throw new IOException("Invalid result");
            return 1;
        }
    };

    private Path program() throws Exception {
        Path executable = temporary.resolve("planner.py");
        Files.writeString(executable, "#!/usr/bin/python3\nimport os, sys\n"
                + "print('{\"graph_version\":\"test\"}', flush=True)\n"
                + "for line in sys.stdin:\n    print('{\"ok\":true}', flush=True)\n");
        assertTrue(executable.toFile().setExecutable(true));
        return executable;
    }

    private static void await(BooleanSupplier condition, int seconds) throws Exception {
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(seconds);
        while (!condition.getAsBoolean() && System.nanoTime() < deadline) Thread.sleep(5);
        assertTrue(condition.getAsBoolean(), "Controlled condition not reached");
    }

    private static <T> FutureTask<T> call(Callable<T> body) {
        var task = new FutureTask<>(body);
        new Thread(task).start();
        return task;
    }

    private PlannerCli<Integer> planner(Path executable, BooleanSupplier snapshot, PlannerCli.ProcessStarter starter) {
        return new PlannerCli<>(executable, temporary.resolve("graph"), PlannerSettings.defaults(), snapshot,
                CHECKS, System::nanoTime, starter);
    }

    @Test
    void closeDuringBackoffCancelsTheOnlyRecoveryAndClosedRemainsTerminal() throws Exception {
        Path executable = program();
        var processes = new CopyOnWriteArrayList<Process>();
        var planner = planner(executable, () -> true, resident -> {
            Process process = PlannerProcessGroup.startServe(executable, temporary.resolve("graph"));
            processes.add(process);
            return process;
        });
        try {
            planner.start();
            await(planner::available, 4);
            processes.get(0).destroyForcibly();
            await(() -> planner.status().state() == PlannerCli.State.RECOVERING, 3);
            planner.close();
            assertEquals(PlannerCli.State.CLOSED, planner.status().state());
            for (int i = 0; i < 20; i++) {
                planner.start();
                assertFalse(planner.status().ready());
                assertThrows(cn.edu.wut.commute.planner.PlannerTransport.UnavailableException.class,
                        () -> planner.run(REQUEST));
            }
            Thread.sleep(1200); // Observe past the cancelled one-second callback.
            assertEquals(1, processes.size());
            assertTrue(processes.stream().noneMatch(Process::isAlive));
            assertEquals(PlannerCli.State.CLOSED, planner.status().state());
        } finally { planner.close(); processes.forEach(Process::destroyForcibly); }
    }

    @Test
    void aRealContinuouslyReadyGenerationResetsBackoffAfterSixtySeconds() throws Exception {
        Path executable = program();
        var processes = new CopyOnWriteArrayList<Process>();
        var delays = new CopyOnWriteArrayList<String>();
        var logger = (ch.qos.logback.classic.Logger) org.slf4j.LoggerFactory.getLogger(PlannerCli.class);
        var appender = new ch.qos.logback.core.AppenderBase<ch.qos.logback.classic.spi.ILoggingEvent>() {
            protected void append(ch.qos.logback.classic.spi.ILoggingEvent event) {
                if (event.getFormattedMessage().contains("lifecycle=RECOVERING delay_ms="))
                    delays.add(event.getFormattedMessage());
            }
        };
        appender.start(); logger.addAppender(appender);
        try (var planner = planner(executable, () -> true, resident -> {
            Process process = PlannerProcessGroup.startServe(executable, temporary.resolve("graph"));
            processes.add(process);
            return process;
        })) {
            planner.start(); await(planner::available, 4);
            processes.get(0).destroyForcibly();
            await(() -> processes.size() == 2 && planner.available(), 5);
            long readyAt = System.nanoTime();
            long until = readyAt + TimeUnit.MILLISECONDS.toNanos(60300);
            long remaining;
            while ((remaining = until - System.nanoTime()) > 0) TimeUnit.NANOSECONDS.sleep(remaining);
            assertTrue(processes.get(1).isAlive());
            System.out.printf("recovery-stable actual_ready_ms=%.3f%n", (System.nanoTime() - readyAt) / 1_000_000.0);
            processes.get(1).destroyForcibly();
            await(() -> processes.size() == 3 && planner.available(), 5);
            assertEquals(List.of("planner lifecycle=RECOVERING delay_ms=1000",
                    "planner lifecycle=RECOVERING delay_ms=1000"), delays);
            assertEquals(1, planner.run(REQUEST));
        } finally {
            processes.forEach(Process::destroyForcibly);
            logger.detachAppender(appender); appender.stop();
        }
        assertTrue(processes.stream().noneMatch(Process::isAlive));
    }

    @Test
    void aGenerationBusyAcrossSixtySecondsResetsBackoffWithoutRevokingItsLease() throws Exception {
        Path executable = program();
        var processes = new CopyOnWriteArrayList<Process>();
        var delays = new CopyOnWriteArrayList<String>();
        var verifying = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        var checks = new ExecutionChecks<Integer>() {
            public void ready(JsonNode envelope) {}
            public Integer result(JsonNode response, JsonNode request) throws IOException {
                verifying.countDown();
                try {
                    if (!release.await(4, TimeUnit.SECONDS)) throw new IOException("Verification gate timed out");
                } catch (InterruptedException interrupted) { throw new IOException("Lease was revoked", interrupted); }
                return CHECKS.result(response, request);
            }
        };
        var logger = (ch.qos.logback.classic.Logger) org.slf4j.LoggerFactory.getLogger(PlannerCli.class);
        var appender = new ch.qos.logback.core.AppenderBase<ch.qos.logback.classic.spi.ILoggingEvent>() {
            protected void append(ch.qos.logback.classic.spi.ILoggingEvent event) {
                if (event.getFormattedMessage().contains("lifecycle=RECOVERING delay_ms="))
                    delays.add(event.getFormattedMessage());
            }
        };
        appender.start(); logger.addAppender(appender);
        try (var planner = new PlannerCli<>(executable, temporary.resolve("graph"), PlannerSettings.defaults(),
                () -> true, checks, System::nanoTime, resident -> {
                    Process process = PlannerProcessGroup.startServe(executable, temporary.resolve("graph"));
                    processes.add(process);
                    return process;
                })) {
            planner.start(); await(planner::available, 4);
            processes.get(0).destroyForcibly();
            await(() -> processes.size() == 2 && planner.available(), 5);
            long readyAt = System.nanoTime();
            TimeUnit.NANOSECONDS.sleep(TimeUnit.SECONDS.toNanos(58));
            var result = call(() -> planner.run(REQUEST));
            assertTrue(verifying.await(1, TimeUnit.SECONDS));
            long until = readyAt + TimeUnit.MILLISECONDS.toNanos(60500);
            long remaining;
            while ((remaining = until - System.nanoTime()) > 0) TimeUnit.NANOSECONDS.sleep(remaining);
            assertTrue(processes.get(1).isAlive());
            System.out.printf("recovery-busy actual_ready_ms=%.3f%n", (System.nanoTime() - readyAt) / 1_000_000.0);
            processes.get(1).destroyForcibly();
            assertTrue(processes.get(1).waitFor(1, TimeUnit.SECONDS));
            Thread.sleep(250); // More than two exit-observer ticks while verification still owns the lease.
            assertFalse(result.isDone(), "Exit observation must not interrupt in-flight verification");
            assertEquals(PlannerCli.State.CLEANING, planner.status().state());
            assertEquals(1, planner.metrics().occupied());
            assertEquals(1, planner.metrics().executing());
            assertTrue(planner.eventsAfter(0).stream().noneMatch(e -> e.action().equals("FINISHED")));
            release.countDown();
            var failure = assertThrows(ExecutionException.class, () -> result.get(1, TimeUnit.SECONDS));
            assertInstanceOf(cn.edu.wut.commute.planner.PlannerTransport.UnavailableException.class, failure.getCause(),
                    "The active lease is not revoked early, but a dead worker cannot pass final isolation verification");
            await(() -> processes.size() == 3 && planner.available(), 5);
            assertEquals(List.of("planner lifecycle=RECOVERING delay_ms=1000",
                    "planner lifecycle=RECOVERING delay_ms=1000"), delays);
            assertEquals(1, planner.run(REQUEST));
            assertEquals(1, planner.metrics().outcomes().get("success"));
            assertEquals(1, planner.metrics().outcomes().get("unavailable"));
            assertEquals(2, planner.eventsAfter(0).stream().filter(e -> e.action().equals("RELEASED")).count());
        } finally {
            release.countDown(); processes.forEach(Process::destroyForcibly);
            logger.detachAppender(appender); appender.stop();
        }
        assertTrue(processes.stream().noneMatch(Process::isAlive));
    }

    @org.junit.jupiter.params.ParameterizedTest
    @org.junit.jupiter.params.provider.ValueSource(strings = {"not-executable", "not-readable", "directory", "interpreter", "snapshot"})
    void clearlyInvalidConfigurationStopsRecoveryAndCannotBeRestartedByHealthOrStart(String fault) throws Exception {
        Path executable = program();
        var validSnapshot = new java.util.concurrent.atomic.AtomicBoolean(!fault.equals("snapshot"));
        switch (fault) {
            case "not-executable" -> assertTrue(executable.toFile().setExecutable(false));
            case "not-readable" -> assertTrue(executable.toFile().setReadable(false));
            case "directory" -> { Files.delete(executable); Files.createDirectory(executable); }
            case "interpreter" -> Files.writeString(executable, "#!/no/such/interpreter\n");
        }
        var attempts = new java.util.concurrent.atomic.AtomicInteger();
        try (var planner = planner(executable, () -> { attempts.incrementAndGet(); return validSnapshot.get(); }, null)) {
            planner.start();
            await(() -> planner.status().state() == PlannerCli.State.FAILED, 3);
            int stopped = attempts.get();
            if (fault.equals("directory")) Files.delete(executable);
            if (fault.equals("not-readable")) assertTrue(executable.toFile().setReadable(true));
            program(); validSnapshot.set(true);
            for (int i = 0; i < 20; i++) { planner.start(); assertFalse(planner.status().ready()); }
            Thread.sleep(1200); // Observe beyond the old one-second recovery timer, not synchronization.
            assertEquals(stopped, attempts.get(), "Configuration repair requires application restart");
            assertEquals(PlannerCli.State.FAILED, planner.status().state());
        }
    }

    @org.junit.jupiter.params.ParameterizedTest
    @org.junit.jupiter.params.provider.ValueSource(strings = {"missing", "not-executable"})
    void aProgramRestoredAfterAFailedProbeStillRecoversWithoutApplicationRestart(String fault) throws Exception {
        Path executable = program();
        if (fault.equals("missing")) Files.delete(executable);
        else assertTrue(executable.toFile().setExecutable(false));
        var probed = new CountDownLatch(1);
        var restored = new CountDownLatch(1);
        var first = new java.util.concurrent.atomic.AtomicBoolean(true);
        var processes = new CopyOnWriteArrayList<Process>();
        try (var planner = new PlannerCli<>(executable, temporary.resolve("graph"), PlannerSettings.defaults(),
                () -> true, CHECKS, System::nanoTime, resident -> {
                    Process process = PlannerProcessGroup.startServe(executable, temporary.resolve("graph"));
                    processes.add(process);
                    return process;
                }, path -> {
                    var available = PlannerProcessGroup.probeExecutable(path);
                    if (first.compareAndSet(true, false)) {
                        assertNotEquals(PlannerProcessGroup.ExecutableProbe.AVAILABLE, available,
                                "The real file probe must first observe the fault");
                        probed.countDown();
                        try { assertTrue(restored.await(2, TimeUnit.SECONDS)); }
                        catch (InterruptedException interrupted) {
                            Thread.currentThread().interrupt();
                            throw new IllegalStateException("File probe interrupted");
                        }
                    }
                    return available;
                })) {
            planner.start();
            assertTrue(probed.await(2, TimeUnit.SECONDS));
            program();
            assertTrue(PlannerProcessGroup.executableAvailable(executable));
            restored.countDown(); // Restore before requireStartupConfiguration can inspect existence.
            await(() -> planner.available() || planner.status().state() == PlannerCli.State.FAILED, 5);
            assertTrue(planner.available(), "A stale failed probe must not make recovery permanently FAILED");
            assertEquals(1, processes.size());
            assertEquals(1, planner.run(REQUEST));
            assertEquals(1, planner.metrics().outcomes().get("success"));
            assertEquals(1, planner.eventsAfter(0).stream().filter(e -> e.action().equals("FINISHED")).count());
            assertEquals(1, planner.eventsAfter(0).stream().filter(e -> e.action().equals("RELEASED")).count());
        } finally { restored.countDown(); processes.forEach(Process::destroyForcibly); }
        assertTrue(processes.stream().noneMatch(Process::isAlive));
    }

    @org.junit.jupiter.params.ParameterizedTest
    @org.junit.jupiter.params.provider.ValueSource(strings = {"missing", "unknown"})
    void aProgramDisappearingDuringTheConfirmingProbeStillRecovers(String fault) throws Exception {
        Path executable = program();
        assertTrue(executable.toFile().setExecutable(false));
        var confirming = new CountDownLatch(1);
        var removed = new CountDownLatch(1);
        var probes = new java.util.concurrent.atomic.AtomicInteger();
        var processes = new CopyOnWriteArrayList<Process>();
        try (var planner = new PlannerCli<>(executable, temporary.resolve("graph"), PlannerSettings.defaults(),
                () -> true, CHECKS, System::nanoTime, resident -> {
                    Process process = PlannerProcessGroup.startServe(executable, temporary.resolve("graph"));
                    processes.add(process);
                    return process;
                }, path -> {
                    if (probes.incrementAndGet() == 2) {
                        confirming.countDown();
                        try { assertTrue(removed.await(2, TimeUnit.SECONDS)); }
                        catch (InterruptedException interrupted) {
                            Thread.currentThread().interrupt();
                            throw new IllegalStateException("File probe interrupted");
                        }
                    }
                    return PlannerProcessGroup.probeExecutable(path);
                })) {
            planner.start();
            assertTrue(confirming.await(2, TimeUnit.SECONDS));
            Files.delete(executable); // The old exists check has already seen a present path.
            if (fault.equals("unknown")) {
                // A real symlink loop produces an indeterminate I/O failure, not absence or denial.
                Files.createSymbolicLink(executable, executable.getFileName());
                assertThrows(FileSystemException.class,
                        () -> Files.readAttributes(executable, java.nio.file.attribute.BasicFileAttributes.class));
            }
            removed.countDown();
            await(() -> planner.status().state() == PlannerCli.State.RECOVERING
                    || planner.status().state() == PlannerCli.State.FAILED, 3);
            assertEquals(PlannerCli.State.RECOVERING, planner.status().state(),
                    "Disappearance during confirmation must not become a permanent configuration failure");
            if (fault.equals("unknown")) Files.delete(executable);
            program();
            await(planner::available, 5);
            assertEquals(1, processes.size());
            assertEquals(1, planner.run(REQUEST));
            assertEquals(1, planner.metrics().outcomes().get("success"));
        } finally { removed.countDown(); processes.forEach(Process::destroyForcibly); }
        assertTrue(processes.stream().noneMatch(Process::isAlive));
    }

    @Test
    void configuredInitialBackoffControlsActualRecoveryWithoutReplayingRequests() throws Exception {
        Path executable = program();
        var processes = new CopyOnWriteArrayList<Process>();
        var launches = new CopyOnWriteArrayList<Long>();
        var settings = new PlannerSettings("", "", "persistent", java.time.Duration.ofSeconds(10),
                java.time.Duration.ofSeconds(6), 65536, 1048576, 10,
                java.time.Duration.ofSeconds(2), java.time.Duration.ofSeconds(90));
        try (var planner = new PlannerCli<>(executable, temporary.resolve("graph"), settings, () -> true,
                CHECKS, System::nanoTime, resident -> {
                    assertTrue(processes.stream().noneMatch(Process::isAlive));
                    Process process = PlannerProcessGroup.startServe(executable, temporary.resolve("graph"));
                    processes.add(process);
                    launches.add(System.nanoTime());
                    return process;
                })) {
            planner.start();
            await(planner::available, 4);
            for (int delay : new int[] {2, 4}) {
                assertEquals(1, planner.run(REQUEST));
                int previous = launches.size();
                long killed = System.nanoTime();
                processes.get(previous - 1).destroyForcibly();
                await(() -> launches.size() == previous + 1 && planner.available(), delay + 4);
                long elapsed = launches.get(previous) - killed;
                System.out.printf("recovery-configured delay_seconds=%d observed_ms=%.3f%n", delay, elapsed / 1_000_000.0);
                assertTrue(elapsed >= TimeUnit.SECONDS.toNanos(delay), "Configured safe delay must be honored");
                assertTrue(elapsed < TimeUnit.SECONDS.toNanos(delay + 3));
                assertEquals(previous + 1, processes.size());
            }
            assertEquals(2, planner.metrics().outcomes().get("success"), "Recovery must not replay a query");
            assertEquals(1, planner.run(REQUEST), "Only an explicit new query runs after recovery");
        } finally { processes.forEach(Process::destroyForcibly); }
        assertTrue(processes.stream().noneMatch(Process::isAlive));
    }

    @Test
    void consecutiveNativeCrashesBackOffDespiteSuccessfulHandshakesAndQueriesAndConcurrentStartCalls() throws Exception {
        Path executable = program();
        var processes = new CopyOnWriteArrayList<Process>();
        var launches = new CopyOnWriteArrayList<Long>();
        try (var planner = planner(executable, () -> true, resident -> {
            assertTrue(processes.stream().noneMatch(Process::isAlive), "No overlapping native generations");
            Process process = PlannerProcessGroup.startServe(executable, temporary.resolve("graph"));
            processes.add(process);
            launches.add(System.nanoTime());
            return process;
        })) {
            planner.start();
            await(planner::available, 4);
            for (int delay : new int[] {1, 2, 4}) {
                assertEquals(1, planner.run(REQUEST), "A brief successful query cannot reset backoff");
                int previous = launches.size();
                Process crashed = processes.get(previous - 1);
                long killed = System.nanoTime();
                crashed.destroyForcibly();
                assertTrue(crashed.waitFor(1, TimeUnit.SECONDS));
                var starts = new ArrayList<FutureTask<Void>>();
                for (int i = 0; i < 16; i++) starts.add(call(() -> {
                    for (int n = 0; n < 30; n++) { planner.start(); planner.status(); }
                    return null;
                }));
                for (var start : starts) start.get(1, TimeUnit.SECONDS);
                await(() -> launches.size() == previous + 1 && planner.available(), delay + 4);
                long elapsed = launches.get(previous) - killed;
                System.out.printf("recovery-native delay_seconds=%d observed_ms=%.3f%n", delay, elapsed / 1_000_000.0);
                assertTrue(elapsed >= TimeUnit.SECONDS.toNanos(delay), "Restart must honor the growing delay");
                assertTrue(elapsed < TimeUnit.SECONDS.toNanos(delay + 3), "Recovery must actually resume");
                assertEquals(previous + 1, launches.size(), "Exactly one recovery launch");
            }
            assertEquals(4, processes.size());
        } finally { processes.forEach(Process::destroyForcibly); }
        assertTrue(processes.stream().noneMatch(Process::isAlive));
    }
}
