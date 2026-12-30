package cn.edu.wut.commute.planner.execution;

import cn.edu.wut.commute.planner.ExecutionChecks;
import cn.edu.wut.commute.planner.PlannerTransport;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import tools.jackson.databind.JsonNode;
import static org.junit.jupiter.api.Assertions.*;

class PlannerEvidenceExportTest {
    @TempDir Path temporary;

    private void child(String mode, boolean enabled) throws Exception {
        var command = new ArrayList<String>();
        command.add(Path.of(System.getProperty("java.home"), "bin", "java").toString());
        if (enabled) command.add("-Dwut.planner.executionEvidence=true");
        command.add("-cp");
        command.add(System.getProperty("java.class.path"));
        command.add(Probe.class.getName());
        command.add(mode);
        var builder = new ProcessBuilder(command).directory(temporary.toFile())
                .redirectErrorStream(true).redirectOutput(temporary.resolve("child.log").toFile());
        builder.environment().put("WUT_PRIVATE_CANARY", "PRIVATE-ENV");
        var child = builder.start();
        try {
            assertTrue(child.waitFor(12, TimeUnit.SECONDS));
            assertEquals(0, child.exitValue(), Files.readString(temporary.resolve("child.log")));
        } finally { if (child.isAlive()) child.destroyForcibly(); }
    }

    @Test void ordinaryJvmNeverExports() throws Exception {
        child("query", false);
        assertFalse(Files.exists(temporary.resolve("planner-events.csv")));
        assertFalse(Files.readString(temporary.resolve("child.log")).contains("WUT_PLANNER_EVIDENCE_OK,"));
    }

    @Test void explicitJvmOptInWritesCompletePrivateAsciiEventsBeforeCloseReturns() throws Exception {
        child("query", true);
        var lines = Files.readAllLines(temporary.resolve("planner-events.csv"), StandardCharsets.US_ASCII);
        assertEquals("sequence,nanoTime,leaseId,action,occupied,waiting,executing,outcome", lines.get(0));
        assertEquals("END,5", lines.get(6));
        assertEquals(List.of("REJECTED", "ADMITTED", "STARTED", "FINISHED", "RELEASED"),
                lines.subList(1, 6).stream().map(line -> line.split(",")[3]).toList());
        assertEquals(List.of("0", "1", "1", "1", "1"),
                lines.subList(1, 6).stream().map(line -> line.split(",")[2]).toList());
        assertTrue(lines.get(1).endsWith(",0,0,0,unavailable"));
        assertTrue(lines.get(5).endsWith(",0,0,0,success"));
        String artifact = Files.readString(temporary.resolve("planner-events.csv"), StandardCharsets.US_ASCII);
        assertFalse(artifact.contains("\r"));
        assertTrue(artifact.endsWith("END,5\n"));
        assertEquals(java.nio.file.attribute.PosixFilePermissions.fromString("rw-------"),
                Files.getPosixFilePermissions(temporary.resolve("planner-events.csv")));
        long previousTime = Long.MIN_VALUE;
        for (int sequence = 1; sequence <= 5; sequence++) {
            String[] fields = lines.get(sequence).split(",", -1);
            assertEquals(8, fields.length);
            assertEquals(sequence, Long.parseLong(fields[0]));
            long time = Long.parseLong(fields[1]);
            assertTrue(time >= previousTime);
            previousTime = time;
        }
        String log = Files.readString(temporary.resolve("child.log"));
        assertEquals(1, log.split("WUT_PLANNER_EVIDENCE_OK,", -1).length - 1);
        assertTrue(("\n" + log).contains("\nWUT_PLANNER_EVIDENCE_OK,5\n"));
        for (String secret : List.of("PRIVATE-ORIGIN", "PRIVATE-DESTINATION", "PRIVATE-RESPONSE", "PRIVATE-GRAPH", "PRIVATE-ENV", temporary.toString())) {
            assertFalse(artifact.contains(secret));
            assertFalse(log.contains(secret));
        }
    }

    @Test void idleFaultObservationIsExportedAsUnavailableWithoutInventingALease() throws Exception {
        child("idle-crash", true);
        var lines = Files.readAllLines(temporary.resolve("planner-events.csv"));
        assertEquals("END,6", lines.get(7));
        assertEquals("0", lines.get(6).split(",")[2]);
        assertTrue(lines.get(6).endsWith(",REJECTED,0,0,0,unavailable"));
    }

    @Test void unconfirmedShutdownNeverExportsEvenIfCleanupLaterCompletes() throws Exception {
        child("unconfirmed", true);
        assertFalse(Files.exists(temporary.resolve("planner-events.csv")));
    }

    @Test void createNewRejectsSymlinksWithoutTouchingTheirTargets() throws Exception {
        Path target = temporary.resolve("private-existing");
        Files.writeString(target, "PRIVATE-EXISTING");
        Files.createSymbolicLink(temporary.resolve("planner-events.csv"), target);
        child("collision", true);
        assertTrue(Files.isSymbolicLink(temporary.resolve("planner-events.csv")));
        assertEquals("PRIVATE-EXISTING", Files.readString(target));
    }

    @Test void createNewNeverTruncatesAnExistingArtifactAndFailureIsExplicit() throws Exception {
        Files.writeString(temporary.resolve("planner-events.csv"), "PRIVATE-EXISTING");
        child("collision", true);
        assertEquals("PRIVATE-EXISTING", Files.readString(temporary.resolve("planner-events.csv")));
    }

    @Test void endTrailerAloneCannotConfirmAWriterThatFailsOnClose() throws Exception {
        child("writer-failure", true);
        assertEquals("END,0\n", Files.readString(temporary.resolve("planner-events.csv")));
        assertFalse(Files.readString(temporary.resolve("child.log")).contains("WUT_PLANNER_EVIDENCE_OK,"));
    }

    @Test void timedOutWriterCannotConfirmLateOrOnRepeatedClose() throws Exception {
        child("writer-timeout", true);
        assertFalse(Files.readString(temporary.resolve("child.log")).contains("WUT_PLANNER_EVIDENCE_OK,"));
    }

    @Test void interruptedCallerCannotStartAnExportOrConfirmIt() throws Exception {
        child("writer-interrupted", true);
        assertFalse(Files.readString(temporary.resolve("child.log")).contains("WUT_PLANNER_EVIDENCE_OK,"));
    }

    @Test void fullCaptureHasAnExactLimitWhileOrdinaryHistoryKeepsItsGap() throws Exception {
        child("capture-limit", true);
        assertEquals("WUT_PLANNER_EVIDENCE_OK,32768\n", Files.readString(temporary.resolve("child.log")));
    }

    @Test void printStreamErrorsCannotBecomeSuccessfulEvidence() throws Exception {
        for (String mode : List.of("stdout-error", "stdout-flush-error")) {
            child(mode, true);
            assertFalse(Files.readString(temporary.resolve("child.log")).contains("WUT_PLANNER_EVIDENCE_OK,"));
        }
    }

    @Test void confirmationUsesTheNativeDescriptorNotAnUninterruptiblePrintStreamWrite() throws Exception {
        child("stdout-write", true);
        assertEquals("WUT_PLANNER_EVIDENCE_OK,0\n", Files.readString(temporary.resolve("child.log")));
    }

    @Test void blockedStdoutFlushCannotExtendCloseOrConfirmAfterRelease() throws Exception {
        child("stdout-blocked", true);
        assertFalse(Files.readString(temporary.resolve("child.log")).contains("WUT_PLANNER_EVIDENCE_OK,"));
    }

    @Test void interruptedConfirmationCallerFailsAndCannotConfirmLate() throws Exception {
        child("stdout-interrupted", true);
        assertFalse(Files.readString(temporary.resolve("child.log")).contains("WUT_PLANNER_EVIDENCE_OK,"));
    }

    /** Own JVM: enablement cannot leak from one application instance or test to another. */
    public static class Probe {
        private static void unconfirmed(Path program) throws Exception {
            var entered = new java.util.concurrent.CountDownLatch(1);
            var release = new java.util.concurrent.CountDownLatch(1);
            var checks = new ExecutionChecks<Integer>() {
                public void ready(JsonNode value) {}
                public Integer result(JsonNode response, JsonNode request) {
                    entered.countDown();
                    boolean done = false;
                    while (!done) {
                        try { release.await(); done = true; } catch (InterruptedException ignored) { }
                    }
                    return 1;
                }
            };
            var defaults = PlannerSettings.defaults();
            var settings = new PlannerSettings("", "", "persistent", defaults.startupTimeout(),
                    java.time.Duration.ofMillis(100), 65536, 1048576, 10);
            var planner = new PlannerCli<>(program, Path.of("graph"), settings, () -> true, checks);
            var caller = java.util.concurrent.Executors.newSingleThreadExecutor();
            planner.start();
            PlannerMetricsIntegrationTest.awaitReady(planner);
            try {
                var pending = caller.submit(() -> planner.run("{}".getBytes()));
                assertTrue(entered.await(2, TimeUnit.SECONDS));
                long started = System.nanoTime();
                assertThrows(IllegalStateException.class, planner::close);
                assertTrue(System.nanoTime() - started < TimeUnit.SECONDS.toNanos(1));
                assertEquals(PlannerCli.State.CLOSING, planner.status().state());
                assertFalse(Files.exists(Path.of("planner-events.csv")));
                release.countDown();
                try { pending.get(2, TimeUnit.SECONDS); } catch (java.util.concurrent.ExecutionException expected) { }
                long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(2);
                while (planner.status().state() != PlannerCli.State.CLOSED && System.nanoTime() < deadline) Thread.sleep(2);
                assertEquals(PlannerCli.State.CLOSED, planner.status().state());
                assertThrows(IllegalStateException.class, planner::close);
                assertFalse(Files.exists(Path.of("planner-events.csv")));
            } finally { release.countDown(); caller.shutdownNow(); }
        }

        private static void controlledWriter(String mode) throws Exception {
            Thread caller = Thread.currentThread();
            var release = new java.util.concurrent.CountDownLatch(1);
            var exited = new java.util.concurrent.CountDownLatch(1);
            var writes = new java.util.concurrent.atomic.AtomicInteger();
            var evidence = new PlannerExecutionEvidence(true, (events, deadline) -> {
                writes.incrementAndGet();
                try {
                    Files.writeString(Path.of("planner-events.csv"), "END,0\n");
                    if (mode.equals("writer-failure")) throw new java.io.IOException("PRIVATE-CLOSE-FAILURE");
                    while (true) {
                        try { release.await(); break; } catch (InterruptedException ignored) { }
                    }
                } finally { exited.countDown(); }
            });
            if (mode.equals("writer-interrupted")) caller.interrupt();
            long started = System.nanoTime();
            try {
                assertThrows(IllegalStateException.class,
                        () -> evidence.finish(started + TimeUnit.MILLISECONDS.toNanos(100), true));
                assertTrue(System.nanoTime() - started < TimeUnit.SECONDS.toNanos(1));
                if (mode.equals("writer-interrupted")) assertTrue(Thread.interrupted());
                assertThrows(IllegalStateException.class, evidence::requireComplete);
            } finally {
                Thread.interrupted();
                release.countDown();
            }
            if (mode.equals("writer-interrupted")) {
                // Give any incorrectly started task time to expose the unwanted write.
                assertFalse(exited.await(200, TimeUnit.MILLISECONDS));
                assertEquals(0, writes.get());
            } else assertTrue(exited.await(1, TimeUnit.SECONDS));
            assertThrows(IllegalStateException.class,
                    () -> evidence.finish(System.nanoTime() + TimeUnit.SECONDS.toNanos(1), true));
            assertThrows(IllegalStateException.class, evidence::requireComplete);
        }

        private static void blockedStdout(boolean interrupt) throws Exception {
            var original = System.out;
            var entered = new java.util.concurrent.CountDownLatch(1);
            var release = new java.util.concurrent.CountDownLatch(1);
            var exited = new java.util.concurrent.CountDownLatch(1);
            var sink = new java.io.ByteArrayOutputStream();
            var flushingThread = new java.util.concurrent.atomic.AtomicReference<Thread>();
            System.setOut(new java.io.PrintStream(sink) {
                @Override public void flush() {
                    flushingThread.set(Thread.currentThread());
                    entered.countDown();
                    try {
                        while (true) {
                            try { release.await(); break; } catch (InterruptedException ignored) { }
                        }
                    } finally { exited.countDown(); }
                }
            });
            var evidence = new PlannerExecutionEvidence(true, (events, deadline) -> {});
            var caller = java.util.concurrent.Executors.newSingleThreadExecutor();
            var callingThread = new java.util.concurrent.atomic.AtomicReference<Thread>();
            var restored = new java.util.concurrent.atomic.AtomicBoolean();
            try {
                long start = System.nanoTime();
                var result = caller.submit(() -> {
                    callingThread.set(Thread.currentThread());
                    try { evidence.finish(start + TimeUnit.MILLISECONDS.toNanos(interrupt ? 2000 : 150), true); }
                    finally { restored.set(Thread.currentThread().isInterrupted()); }
                });
                assertTrue(entered.await(1, TimeUnit.SECONDS));
                if (interrupt) callingThread.get().interrupt();
                var failed = assertThrows(java.util.concurrent.ExecutionException.class,
                        () -> result.get(1, TimeUnit.SECONDS));
                assertInstanceOf(IllegalStateException.class, failed.getCause());
                assertEquals(interrupt, restored.get());
                assertThrows(IllegalStateException.class, evidence::requireComplete);
                assertThrows(IllegalStateException.class,
                        () -> evidence.finish(System.nanoTime() + TimeUnit.SECONDS.toNanos(1), true));
            } finally {
                release.countDown();
                assertTrue(exited.await(1, TimeUnit.SECONDS));
                caller.shutdownNow();
                assertTrue(caller.awaitTermination(2, TimeUnit.SECONDS));
                flushingThread.get().join(2000);
                assertFalse(flushingThread.get().isAlive());
                System.setOut(original);
            }
            assertFalse(sink.toString(StandardCharsets.US_ASCII).contains("WUT_PLANNER_EVIDENCE_OK,"));
            assertThrows(IllegalStateException.class, evidence::requireComplete);
        }

        public static void main(String[] args) throws Exception {
            if (args[0].equals("capture-limit")) {
                PlannerExecutionEvidenceTest.fullCaptureHasAnExactLimitWhileOrdinaryHistoryKeepsItsGap();
                return;
            }
            if (args[0].equals("stdout-write")) {
                var original = System.out;
                var written = new java.util.concurrent.atomic.AtomicBoolean();
                var release = new java.util.concurrent.CountDownLatch(1);
                System.setOut(new java.io.PrintStream(java.io.OutputStream.nullOutputStream()) {
                    @Override public void write(byte[] bytes, int offset, int length) {
                        written.set(true);
                        while (true) {
                            try { release.await(); return; } catch (InterruptedException ignored) { }
                        }
                    }
                });
                var evidence = new PlannerExecutionEvidence(true, (events, deadline) -> {});
                var caller = java.util.concurrent.Executors.newSingleThreadExecutor();
                try {
                    var result = caller.submit(() -> evidence.finish(System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(150), true));
                    result.get(1, TimeUnit.SECONDS);
                    evidence.requireComplete();
                    evidence.finish(System.nanoTime() + TimeUnit.SECONDS.toNanos(1), true);
                    assertFalse(written.get());
                } finally {
                    release.countDown();
                    caller.shutdownNow();
                    assertTrue(caller.awaitTermination(2, TimeUnit.SECONDS));
                    System.setOut(original);
                }
                return;
            }
            if (args[0].equals("stdout-error") || args[0].equals("stdout-flush-error")) {
                System.setOut(new java.io.PrintStream(new java.io.OutputStream() {
                    public void write(int value) throws java.io.IOException { throw new java.io.IOException("PRIVATE-STDOUT"); }
                    public void flush() throws java.io.IOException {
                        if (args[0].equals("stdout-flush-error")) throw new java.io.IOException("PRIVATE-STDOUT-FLUSH");
                    }
                }));
                if (args[0].equals("stdout-error")) System.out.print("preexisting failure");
                var evidence = new PlannerExecutionEvidence(true, (events, deadline) -> {});
                var failed = assertThrows(IllegalStateException.class,
                        () -> evidence.finish(System.nanoTime() + TimeUnit.SECONDS.toNanos(1), true));
                assertEquals("Planner execution evidence failed", failed.getMessage());
                assertNull(failed.getCause());
                assertThrows(IllegalStateException.class, evidence::requireComplete);
                assertThrows(IllegalStateException.class,
                        () -> evidence.finish(System.nanoTime() + TimeUnit.SECONDS.toNanos(1), true));
                return;
            }
            if (args[0].equals("stdout-blocked") || args[0].equals("stdout-interrupted")) {
                blockedStdout(args[0].equals("stdout-interrupted"));
                return;
            }
            if (args[0].startsWith("writer-")) { controlledWriter(args[0]); return; }
            Path program = Path.of("worker.sh");
            Files.writeString(program, "#!/bin/sh\necho $$ > worker.pid\nprintf '%s\\n' '{\"graph_version\":\"fixture\"}'\nwhile IFS= read -r line; do printf '%s\\n' '{\"secret\":\"PRIVATE-RESPONSE\"}'; done\n");
            if (!program.toFile().setExecutable(true)) throw new AssertionError();
            if (args[0].equals("unconfirmed")) { unconfirmed(program); return; }
            var checks = new ExecutionChecks<Integer>() {
                public void ready(JsonNode value) {}
                public Integer result(JsonNode response, JsonNode request) { return 1; }
            };
            var planner = new PlannerCli<>(program, Path.of("PRIVATE-GRAPH"), true, () -> true, checks);
            if (args[0].equals("query") || args[0].equals("idle-crash")) {
                assertThrows(PlannerTransport.UnavailableException.class, () -> planner.run("{}".getBytes()));
                planner.start();
                PlannerMetricsIntegrationTest.awaitReady(planner);
                assertEquals(1, planner.run("{\"origin\":\"PRIVATE-ORIGIN\",\"destination\":\"PRIVATE-DESTINATION\"}".getBytes(StandardCharsets.UTF_8)));
                for (String secret : List.of("PRIVATE-ORIGIN", "PRIVATE-DESTINATION", "PRIVATE-RESPONSE", "PRIVATE-GRAPH", "PRIVATE-ENV"))
                    assertFalse(planner.metrics().toString().contains(secret));
            }
            if (args[0].equals("idle-crash")) {
                ProcessHandle.of(Long.parseLong(Files.readString(Path.of("worker.pid")).trim())).orElseThrow().destroyForcibly();
                long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(2);
                while (planner.metrics().crashes() == 0 && System.nanoTime() < deadline) Thread.sleep(2);
                assertEquals(1, planner.metrics().crashes());
                assertThrows(PlannerTransport.UnavailableException.class, () -> planner.run("{}".getBytes()));
            }
            if (args[0].equals("collision")) {
                var failure = assertThrows(IllegalStateException.class, planner::close);
                assertEquals("Planner execution evidence failed", failure.getMessage());
                assertNull(failure.getCause(), "Do not expose filesystem paths or source text");
            } else {
                planner.close();
                if (Boolean.getBoolean("wut.planner.executionEvidence")) {
                    String data = Files.readString(Path.of("planner-events.csv"));
                    assertTrue(data.endsWith("END," + planner.eventsAfter(0).size() + "\n"));
                    planner.close();
                    assertEquals(data, Files.readString(Path.of("planner-events.csv")));
                }
            }
        }
    }
}
