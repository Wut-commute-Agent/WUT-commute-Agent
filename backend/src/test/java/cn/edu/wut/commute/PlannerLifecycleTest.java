package cn.edu.wut.commute;

import cn.edu.wut.commute.planner.PlannerResultValidator;
import cn.edu.wut.commute.planner.PlannerTransport;
import cn.edu.wut.commute.planner.execution.PlannerCli;
import cn.edu.wut.commute.planner.execution.PlannerSettings;
import cn.edu.wut.commute.query.PlanningResult;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Duration;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import static org.junit.jupiter.api.Assertions.*;

class PlannerLifecycleTest {
    @TempDir Path temporary;
    private static final byte[] REQUEST = "{\"origin\":{\"node_id\":\"a\"},\"destination\":{\"node_id\":\"b\"},\"time\":{\"mode\":\"depart_now\",\"value\":null}}".getBytes(java.nio.charset.StandardCharsets.UTF_8);
    private static final String READY = "printf '%s\\n' '{\"ready\":true,\"schema_version\":\"0.2\",\"graph_version\":\"test\"}'\n";
    private static final String RESULT = "printf '%s\\n' '{\"schema_version\":\"0.2\",\"status\":\"NO_ROUTE\",\"error\":{\"code\":\"NO_EDGE\"}}'\n";

    private Path program(String body) throws Exception {
        Path file = Files.createTempFile(temporary, "planner-", ".sh");
        Files.writeString(file, "#!/bin/sh\n" + body);
        assertTrue(file.toFile().setExecutable(true));
        return file;
    }
    private PlannerCli<PlanningResult> planner(Path program, int startupMs, int outputBytes) {
        return new PlannerCli<>(program, temporary.resolve("graph"), new PlannerSettings("", "", "persistent",
                Duration.ofMillis(startupMs), Duration.ofMillis(800), 65536, outputBytes, 10), () -> true,
                new PlannerResultValidator("test"));
    }
    static void ready(PlannerCli<?> planner) throws Exception {
        long until = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
        while (!planner.available() && System.nanoTime() < until) Thread.sleep(5);
        assertTrue(planner.available(), "Worker must become ready without a planning request: " + planner.status());
    }

    @Test void unconfirmedCommunicationTaskKeepsQuarantineAndCloseDoesNotClaimSuccess() throws Exception {
        Path starts = temporary.resolve("quarantined-starts");
        Path executable = program("echo $$ >> '" + starts + "'\n" + READY + "exec sleep 30\n");
        var entered = new java.util.concurrent.CountDownLatch(1);
        var release = new java.util.concurrent.CountDownLatch(1);
        var validator = new PlannerResultValidator("test");
        var settings = new PlannerSettings("", "", "persistent", Duration.ofMillis(100), Duration.ofMillis(150), 65536, 1048576, 10);
        var checks = new cn.edu.wut.commute.planner.ExecutionChecks<PlanningResult>() {
            public void ready(tools.jackson.databind.JsonNode node) throws java.io.IOException {
                validator.ready(node); entered.countDown();
                boolean interrupted = false;
                for (;;) {
                    try { release.await(); break; }
                    catch (InterruptedException e) { interrupted = true; }
                }
                if (interrupted) Thread.currentThread().interrupt();
            }
            public PlanningResult result(tools.jackson.databind.JsonNode response, tools.jackson.databind.JsonNode request) throws java.io.IOException {
                return validator.result(response, request);
            }
        };
        var planner = new PlannerCli<>(executable, temporary.resolve("graph"), settings, () -> true, checks);
        try {
            planner.start();
            assertTrue(entered.await(2, TimeUnit.SECONDS));
            long until = System.nanoTime() + TimeUnit.SECONDS.toNanos(2);
            while (planner.status().state() == PlannerCli.State.STARTING && System.nanoTime() < until) Thread.sleep(5);
            assertEquals(PlannerCli.State.CLEANING, planner.status().state());
            assertFalse(planner.available());
            // A new start attempt and health reads must not bypass the unconfirmed I/O task.
            planner.start();
            assertEquals(1, Files.readAllLines(starts).size());
            long started = System.nanoTime();
            planner.close();
            assertTrue(System.nanoTime() - started < TimeUnit.MILLISECONDS.toNanos(700));
            assertEquals(PlannerCli.State.CLOSING, planner.status().state(), "A live communication task prevents confirmed CLOSED");
            assertEquals(1, Files.readAllLines(starts).size());
            release.countDown();
            while (planner.status().state() != PlannerCli.State.CLOSED && System.nanoTime() < until) Thread.sleep(5);
            assertEquals(PlannerCli.State.CLOSED, planner.status().state());
        } finally { release.countDown(); planner.close(); }
    }

    @Test void idleExitObserverCannotInterruptAnInFlightFinalVerificationLease() throws Exception {
        Path pid = temporary.resolve("observer-pid");
        Path executable = program("echo $$ > '" + pid + "'\n" + READY + "while IFS= read -r line; do " + RESULT + "done\n");
        var verified = new java.util.concurrent.atomic.AtomicBoolean();
        var entered = new java.util.concurrent.CountDownLatch(1);
        var release = new java.util.concurrent.CountDownLatch(1);
        var interrupted = new java.util.concurrent.CountDownLatch(1);
        var validator = new PlannerResultValidator("test");
        var checks = new cn.edu.wut.commute.planner.ExecutionChecks<PlanningResult>() {
            public void ready(tools.jackson.databind.JsonNode node) throws java.io.IOException { validator.ready(node); }
            public PlanningResult result(tools.jackson.databind.JsonNode response, tools.jackson.databind.JsonNode request) throws java.io.IOException {
                var result = validator.result(response, request); verified.set(true); return result;
            }
        };
        try (var planner = new PlannerCli<>(executable, temporary.resolve("graph"), true, () -> {
            if (verified.compareAndSet(true, false)) {
                entered.countDown();
                try { release.await(); }
                catch (InterruptedException e) { interrupted.countDown(); Thread.currentThread().interrupt(); }
            }
            return true;
        }, checks)) {
            planner.start(); ready(planner);
            var caller = java.util.concurrent.Executors.newSingleThreadExecutor();
            try {
                var result = caller.submit(() -> planner.run(REQUEST));
                assertTrue(entered.await(2, TimeUnit.SECONDS));
                ProcessHandle.of(Long.parseLong(Files.readString(pid).strip())).orElseThrow().destroyForcibly();
                assertFalse(interrupted.await(250, TimeUnit.MILLISECONDS), "Exit observer must not revoke the active final-validation lease");
                assertFalse(planner.status().ready());
                assertNotEquals(PlannerCli.State.READY, planner.status().state(), "A killed worker cannot report READY while awaiting the observer");
                release.countDown();
                var failure = assertThrows(java.util.concurrent.ExecutionException.class,
                        () -> result.get(2, TimeUnit.SECONDS));
                assertInstanceOf(PlannerTransport.UnavailableException.class, failure.getCause(),
                        "Final verification must reject the dead generation without revoking its active lease early");
                ready(planner);
            } finally { release.countDown(); caller.shutdownNow(); }
        }
    }

    @Test void readyHandshakeCannotPublishReadyAfterTheSnapshotBecomesInvalid() throws Exception {
        var valid = new java.util.concurrent.atomic.AtomicBoolean(true);
        var validator = new PlannerResultValidator("test");
        var checked = new java.util.concurrent.CountDownLatch(1);
        var checks = new cn.edu.wut.commute.planner.ExecutionChecks<PlanningResult>() {
            public void ready(tools.jackson.databind.JsonNode node) throws java.io.IOException {
                validator.ready(node); valid.set(false); checked.countDown();
            }
            public PlanningResult result(tools.jackson.databind.JsonNode response, tools.jackson.databind.JsonNode request) throws java.io.IOException {
                return validator.result(response, request);
            }
        };
        Path executable = program(READY + "exec sleep 30\n");
        try (var planner = new PlannerCli<>(executable, temporary.resolve("graph"), true, valid::get, checks)) {
            planner.start();
            assertTrue(checked.await(2, TimeUnit.SECONDS));
            long until = System.nanoTime() + TimeUnit.SECONDS.toNanos(2);
            while (planner.status().state() == PlannerCli.State.STARTING && System.nanoTime() < until) Thread.sleep(5);
            assertFalse(planner.available(), "Ready publication must recheck the selected snapshot after handshake validation");
            assertNotEquals(PlannerCli.State.READY, planner.status().state());
        }
    }

    @Test void startupFramesAreBoundedAndAStderrFloodCannotExtendTheStartupDeadline() throws Exception {
        for (String fault : new String[] {
                "printf '%0257d' 0; exec sleep 30\n",
                "printf '{}'; exec sleep 30\n",
                "while :; do printf '%04096d' 0 >&2; done\n",
                "printf '%s\\n' '{\"ready\":true,\"schema_version\":\"0.2\",\"graph_version\":\"wrong\"}'; exec sleep 30\n"}) {
            Path pid = Files.createTempFile(temporary, "pid-", ".txt");
            Path executable = program("echo $$ > '" + pid + "'\n" + fault);
            try (var planner = planner(executable, 300, 256)) {
                long started = System.nanoTime();
                planner.start();
                long until = started + TimeUnit.MILLISECONDS.toNanos(900);
                while ((planner.status().state() == PlannerCli.State.STARTING || planner.status().state() == PlannerCli.State.CLEANING)
                        && System.nanoTime() < until) Thread.sleep(5);
                assertEquals(PlannerCli.State.RECOVERING, planner.status().state(), "Failed startup must be cleaned, not stay STARTING forever");
                assertTrue(System.nanoTime() - started < TimeUnit.MILLISECONDS.toNanos(900));
                assertFalse(planner.available());
                assertNull(planner.status().handshakeMs());
                assertThrows(PlannerTransport.UnavailableException.class, () -> planner.run(REQUEST));
                long process = Long.parseLong(Files.readString(pid).strip());
                assertFalse(ProcessHandle.of(process).map(ProcessHandle::isAlive).orElse(false));
            }
        }
    }

    @Test void legalHandshakeAtTheByteLimitSucceedsDespiteStderrNoiseAndStartIsIdempotent() throws Exception {
        String envelope = "{\"ready\":true,\"schema_version\":\"0.2\",\"graph_version\":\"test\"}";
        Path starts = temporary.resolve("noise-starts");
        Path executable = program("echo $$ >> '" + starts + "'\ni=0; while [ $i -lt 100 ]; do printf '%04096d' 0 >&2; i=$((i+1)); done\n"
                + "printf '%s\\n' '" + envelope + " ".repeat(256 - envelope.length()) + "'\n"
                + "while IFS= read -r line; do " + RESULT + "done\n");
        try (var planner = planner(executable, 1000, 256)) {
            for (int i = 0; i < 30; i++) planner.start();
            ready(planner);
            assertEquals(1, Files.readAllLines(starts).size());
            assertInstanceOf(PlanningResult.NoRoute.class, planner.run(REQUEST));
            assertThrows(java.io.IOException.class, () -> planner.run(new byte[65537]));
        }
    }

    @Test void closeDuringBlockedHandshakeIsBoundedAndClosedIsTerminal() throws Exception {
        Path pid = temporary.resolve("startup-pid");
        Path executable = program("echo $$ > '" + pid + "'\nexec sleep 30\n");
        var planner = planner(executable, 10000, 1048576);
        planner.start();
        long until = System.nanoTime() + TimeUnit.SECONDS.toNanos(2);
        while (!Files.exists(pid) && System.nanoTime() < until) Thread.sleep(5);
        assertTrue(Files.exists(pid));
        long process = Long.parseLong(Files.readString(pid).strip());
        long started = System.nanoTime();
        planner.close();
        assertTrue(System.nanoTime() - started < TimeUnit.MILLISECONDS.toNanos(1300));
        assertEquals(PlannerCli.State.CLOSED, planner.status().state());
        assertFalse(ProcessHandle.of(process).map(ProcessHandle::isAlive).orElse(false));
        planner.start();
        assertThrows(PlannerTransport.UnavailableException.class, () -> planner.run(REQUEST));
        assertEquals(PlannerCli.State.CLOSED, planner.status().state());
    }

    @Test void closeForcesAnUnresponsiveResidentToExitWithoutRestarting() throws Exception {
        Path marker = temporary.resolve("blocked-worker");
        Path executable = program(READY + "read -r request\necho $$ >> '" + marker + "'\nexec sleep 30\n");
        var planner = planner(executable, 2000, 1048576);
        var caller = java.util.concurrent.Executors.newSingleThreadExecutor();
        try {
            planner.start();
            ready(planner);
            var task = caller.submit(() -> planner.run(REQUEST));
            long until = System.nanoTime() + TimeUnit.SECONDS.toNanos(2);
            while ((!Files.exists(marker) || Files.size(marker) == 0) && System.nanoTime() < until) Thread.sleep(5);
            long pid = Long.parseLong(Files.readString(marker).strip());
            long start = System.nanoTime();
            planner.close();
            assertTrue(System.nanoTime() - start < TimeUnit.MILLISECONDS.toNanos(1300));
            assertThrows(java.util.concurrent.ExecutionException.class, () -> task.get(1, TimeUnit.SECONDS));
            assertFalse(ProcessHandle.of(pid).map(ProcessHandle::isAlive).orElse(false));
            planner.start();
            assertEquals(PlannerCli.State.CLOSED, planner.status().state());
            assertThrows(PlannerTransport.UnavailableException.class, () -> planner.run(REQUEST));
            assertEquals(1, Files.readAllLines(marker).size());
        } finally { planner.close(); caller.shutdownNow(); }
    }

    @Test void cliCloseAlsoTerminatesItsInFlightProcessWithinTheConfiguredWindow() throws Exception {
        Path marker = temporary.resolve("cli-pid");
        Path executable = program("echo $$ > '" + marker + "'\nexec sleep 30\n");
        var settings = new PlannerSettings("", "", "cli", Duration.ofSeconds(1), Duration.ofMillis(800), 65536, 1048576, 10);
        var planner = new PlannerCli<>(executable, temporary.resolve("graph"), settings, () -> true, new PlannerResultValidator("test"));
        var callers = java.util.concurrent.Executors.newSingleThreadExecutor();
        try {
            planner.start();
            var task = callers.submit(() -> planner.run(REQUEST));
            long until = System.nanoTime() + TimeUnit.SECONDS.toNanos(2);
            while (!Files.exists(marker) && System.nanoTime() < until) Thread.sleep(5);
            assertTrue(Files.exists(marker));
            long pid = Long.parseLong(Files.readString(marker).strip());
            long started = System.nanoTime();
            planner.close();
            assertTrue(System.nanoTime() - started < TimeUnit.MILLISECONDS.toNanos(1300));
            assertFalse(ProcessHandle.of(pid).map(ProcessHandle::isAlive).orElse(false), "CLI close must own and terminate active CLI processes too");
            assertThrows(java.util.concurrent.ExecutionException.class, () -> task.get(1, TimeUnit.SECONDS));
            assertEquals(PlannerCli.State.CLOSED, planner.status().state());
        } finally { planner.close(); callers.shutdownNow(); }
    }

    @Test void nativeProcessReceivesOnlyTheMinimalApprovedEnvironment() throws Exception {
        Path leaked = temporary.resolve("environment-leaked");
        Path executable = program("if [ -n \"${HOME:-}${WUT_PLANNER_EXE:-}${WUT_LIFECYCLE_PRIVATE_TOKEN:-}\" ]; then touch '" + leaked + "'; fi\n"
                + READY + "while IFS= read -r line; do " + RESULT + "done\n");
        try (var planner = planner(executable, 1000, 1048576)) {
            planner.start(); ready(planner);
            assertFalse(Files.exists(leaked), "Inherited home, deployment configuration and credentials must not cross the process boundary");
            assertInstanceOf(PlanningResult.NoRoute.class, planner.run(REQUEST));
        }
    }

    @Test void closingAllowsAnInFlightResultButRejectsNewWorkAndNeverRestarts() throws Exception {
        Path sent = temporary.resolve("sent");
        Path release = temporary.resolve("release");
        Path starts = temporary.resolve("starts");
        Path executable = program("echo $$ >> '" + starts + "'\n" + READY
                + "while IFS= read -r line; do touch '" + sent + "'\n"
                + "while [ ! -e '" + release + "' ]; do sleep 0.01; done\n" + RESULT + "done\n");
        var planner = planner(executable, 1000, 1048576);
        var callers = java.util.concurrent.Executors.newFixedThreadPool(2);
        try {
            planner.start(); ready(planner);
            var result = callers.submit(() -> planner.run(REQUEST));
            long until = System.nanoTime() + TimeUnit.SECONDS.toNanos(2);
            while (!Files.exists(sent) && System.nanoTime() < until) Thread.sleep(5);
            assertTrue(Files.exists(sent));
            var close = callers.submit(planner::close);
            while (planner.status().state() != PlannerCli.State.CLOSING && System.nanoTime() < until) Thread.sleep(5);
            assertThrows(PlannerTransport.UnavailableException.class, () -> planner.run(REQUEST));
            assertThrows(java.util.concurrent.TimeoutException.class, () -> close.get(100, TimeUnit.MILLISECONDS),
                    "Close must wait for the bounded in-flight lease rather than immediately killing it");
            Files.createFile(release);
            assertInstanceOf(PlanningResult.NoRoute.class, result.get(2, TimeUnit.SECONDS), "Within-window work should finish gracefully");
            close.get(2, TimeUnit.SECONDS);
            assertEquals(PlannerCli.State.CLOSED, planner.status().state());
            planner.start();
            assertEquals(1, Files.readAllLines(starts).size(), "Closed is terminal");
            assertFalse(ProcessHandle.of(Long.parseLong(Files.readAllLines(starts).get(0))).map(ProcessHandle::isAlive).orElse(false));
        } finally { Files.writeString(release, ""); planner.close(); callers.shutdownNow(); }
    }

    @Test void crashCleansBeforeAutomaticRecoveryAndNeverReplaysTheFailedRequest() throws Exception {
        Path requests = temporary.resolve("requests");
        Path failed = temporary.resolve("failed");
        Path starts = temporary.resolve("starts");
        Path executable = program("echo $$ >> '" + starts + "'\n" + READY
                + "while IFS= read -r line; do echo $$ >> '" + requests + "'\n"
                + "if [ ! -e '" + failed + "' ]; then touch '" + failed + "'; exit 1; fi\n" + RESULT + "done\n");
        try (var planner = planner(executable, 1000, 1048576)) {
            planner.start();
            ready(planner);
            assertThrows(java.io.IOException.class, () -> planner.run(REQUEST));
            ready(planner);
            assertEquals(1, Files.readAllLines(requests).size(), "Recovery must not replay the failed request");
            var pids = Files.readAllLines(starts);
            assertEquals(2, pids.size());
            assertFalse(ProcessHandle.of(Long.parseLong(pids.get(0))).map(ProcessHandle::isAlive).orElse(false),
                    "Replacement must wait for confirmed old-process cleanup");
            assertInstanceOf(PlanningResult.NoRoute.class, planner.run(REQUEST));
            assertEquals(2, Files.readAllLines(requests).size());
        }
    }
}
