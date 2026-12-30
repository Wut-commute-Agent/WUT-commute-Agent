package cn.edu.wut.commute.planner.execution;

import cn.edu.wut.commute.planner.ExecutionChecks;
import cn.edu.wut.commute.planner.PlannerTransport;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.function.BooleanSupplier;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import tools.jackson.databind.JsonNode;
import static org.junit.jupiter.api.Assertions.*;

class PlannerFaultIsolationTest {
    @TempDir Path temporary;
    private static final byte[] REQUEST = "{}".getBytes(StandardCharsets.UTF_8);
    private static final ExecutionChecks<Integer> CHECKS = new ExecutionChecks<>() {
        public void ready(JsonNode envelope) {}
        public Integer result(JsonNode response, JsonNode request) throws IOException {
            if (!response.path("ok").asBoolean()) throw new IOException("Invalid result");
            return 1;
        }
    };

    private Path program(String body) throws Exception {
        return program("print('{\"graph_version\":\"test\"}', flush=True)", body);
    }

    private Path program(String handshake, String body) throws Exception {
        Path file = temporary.resolve("planner.py");
        Files.writeString(file, "#!/usr/bin/python3\nimport os, sys, time, pathlib\n"
                + "root = pathlib.Path(" + quote(temporary.toString()) + ")\n"
                + "persistent = '--serve' in sys.argv\n"
                + "with (root / 'starts').open('a') as f: f.write(str(os.getpid()) + '\\n')\n"
                + "if persistent:\n    " + handshake.replace("\n", "\n    ") + "\n" + body);
        assertTrue(file.toFile().setExecutable(true));
        return file;
    }

    private static String quote(String value) { return "'" + value.replace("'", "\\'") + "'"; }
    private static <T> FutureTask<T> call(Callable<T> body) {
        var task = new FutureTask<>(body);
        new Thread(task).start();
        return task;
    }
    private static void await(BooleanSupplier condition) throws Exception {
        long until = System.nanoTime() + TimeUnit.SECONDS.toNanos(4);
        while (!condition.getAsBoolean() && System.nanoTime() < until) Thread.sleep(5);
        assertTrue(condition.getAsBoolean(), "Controlled condition not reached");
    }
    private void marker(String name) throws Exception { await(() -> Files.exists(temporary.resolve(name))); }
    private void release(String name) throws Exception { Files.writeString(temporary.resolve(name), "go"); }
    private static void ready(PlannerCli<?> planner) throws Exception {
        planner.start();
        await(planner::available);
    }
    private static List<PlannerCli.ExecutionEvent> events(PlannerCli<?> planner, String action, int count) throws Exception {
        return PlannerBoundedHttpTest.awaitEvents(planner, action, count);
    }
    private static void once(PlannerCli<?> planner, int count) throws Exception {
        for (String action : List.of("FINISHED", "RELEASED")) {
            var found = events(planner, action, count);
            assertEquals(count, found.size());
            assertEquals(count, found.stream().map(PlannerCli.ExecutionEvent::leaseId).distinct().count());
        }
        var released = events(planner, "RELEASED", count);
        assertEquals(0, released.get(released.size() - 1).occupied());
        for (var e : planner.eventsAfter(0)) {
            assertEquals(e.occupied(), e.executing() + e.waiting(), e.toString());
            assertTrue(e.executing() <= 1 && e.waiting() <= 9, e.toString());
        }
    }

    private static byte[] inputAtLimit() {
        byte[] json = "{\"label\":\"汉\"}".getBytes(StandardCharsets.UTF_8);
        return (new String(json, StandardCharsets.UTF_8) + " ".repeat(65536 - json.length)).getBytes(StandardCharsets.UTF_8);
    }

    private static String fullPipe() {
        return "import fcntl, array, termios\n"
                + "capacity = fcntl.fcntl(0, fcntl.F_SETPIPE_SZ, 4096)\n"
                + "(root / 'configured').touch()\n"
                + "while True:\n"
                + "    available = array.array('i', [0])\n"
                + "    fcntl.ioctl(0, termios.FIONREAD, available, True)\n"
                + "    if available[0] == capacity: break\n"
                + "    time.sleep(0.002)\n"
                + "(root / 'full.tmp').write_text(str(capacity) + ' ' + str(available[0]))\n"
                + "(root / 'full.tmp').rename(root / 'full')\n";
    }

    private void assertFullPipe() throws Exception {
        marker("full");
        String[] counts = Files.readString(temporary.resolve("full")).split(" ");
        int capacity = Integer.parseInt(counts[0]);
        assertTrue(capacity > 0 && capacity < 65536, "Kernel pipe must be smaller than the attempted write");
        assertEquals(capacity, Integer.parseInt(counts[1]),
                "Real kernel pipe is full; 64 KiB write cannot complete without a reader");
        System.out.printf("fault-pipe capacity_bytes=%d occupied_bytes=%s attempted_bytes=65536%n", capacity, counts[1]);
    }

    private void assertProcessesStopped() throws Exception {
        for (String pid : Files.readAllLines(temporary.resolve("starts")))
            await(() -> ProcessHandle.of(Long.parseLong(pid)).map(p -> !p.isAlive()).orElse(true));
    }

    private PlannerCli<Integer> blockedPipePlanner(Path executable, boolean persistent) {
        var defaults = PlannerSettings.defaults();
        var settings = new PlannerSettings("", "", persistent ? "persistent" : "cli", defaults.startupTimeout(),
                defaults.shutdownTimeout(), 65536, 1048576, 10);
        Path graph = temporary.resolve("graph");
        return new PlannerCli<>(executable, graph, settings, () -> true, CHECKS, System::nanoTime, resident -> {
            Process process = resident ? PlannerProcessGroup.startServe(executable, graph) : PlannerProcessGroup.start(executable, graph);
            try { marker("configured"); }
            catch (Exception failure) { process.destroyForcibly(); throw new IOException(failure); }
            return process;
        });
    }

    @ParameterizedTest @ValueSource(booleans = {true, false})
    void outputOverflowIsReportedEvenWhileStdinWriteIsReallyBlocked(boolean persistent) throws Exception {
        Path executable = program(fullPipe()
                + "while True: os.write(1, b'x' * 8192)\n");
        try (var planner = blockedPipePlanner(executable, persistent)) {
            ready(planner);
            var result = call(() -> planner.run(inputAtLimit()));
            assertFullPipe();
            var error = assertThrows(ExecutionException.class, () -> result.get(2, TimeUnit.SECONDS));
            assertInstanceOf(IOException.class, error.getCause(), "Read overflow must not wait for the blocked writer's five-second timeout");
            once(planner, 1);
            assertProcessesStopped();
        }
    }

    @org.junit.jupiter.api.Test
    void cliParentExitDoesNotHideOutputOverflowBehindInheritedStdin() throws Exception {
        Path executable = program(fullPipe()
                + "child = os.fork()\n"
                + "if not child:\n"
                + "    time.sleep(30) # Retain stdin even after the reader rejects stdout.\n"
                + "    os._exit(0)\n"
                + "(root / 'tree').write_text(str(os.getpid()) + '\\n' + str(child))\n"
                + "while not (root / 'overflow').exists(): time.sleep(0.002)\n"
                + "try:\n"
                + "    while True: os.write(1, b'x' * 8192)\n"
                + "except BrokenPipeError:\n"
                + "    (root / 'output-closed').touch()\n"
                + "    os._exit(0)\n");
        var nativeProcess = new java.util.concurrent.atomic.AtomicReference<Process>();
        try (var planner = planner(executable, false, resident -> {
            Process process = PlannerProcessGroup.start(executable, temporary.resolve("graph"));
            nativeProcess.set(process);
            try { marker("configured"); }
            catch (Exception failure) { process.destroyForcibly(); throw new IOException(failure); }
            return process;
        }, CHECKS)) {
            var result = call(() -> planner.run(inputAtLimit()));
            try {
                assertFullPipe();
                marker("tree");
                Thread.sleep(200); // Fault ordering: both real pipe operations enter before overflow/parent exit.
                assertFalse(result.isDone(), "Inherited stdin must still hold the native writer");
                release("overflow");
                long started = System.nanoTime();
                assertTrue(nativeProcess.get().waitFor(1, TimeUnit.SECONDS), "Actual native parent must exit while child retains stdin");
                var failure = assertThrows(ExecutionException.class, () -> result.get(2, TimeUnit.SECONDS));
                assertInstanceOf(IOException.class, failure.getCause(), "Read failure must wake supervision after parent exit");
                assertEquals("Planner output limit exceeded", failure.getCause().getMessage());
                System.out.printf("fault-cli-parent-exit response_ms=%.3f%n", (System.nanoTime() - started) / 1_000_000.0);
                once(planner, 1);
                for (String pid : Files.readAllLines(temporary.resolve("tree")))
                    assertFalse(ProcessHandle.of(Long.parseLong(pid)).map(ProcessHandle::isAlive).orElse(false));
            } finally { release("overflow"); }
        }
    }

    private PlannerCli<Integer> planner(Path executable, boolean persistent, PlannerCli.ProcessStarter starter,
                                        ExecutionChecks<Integer> checks) {
        var defaults = PlannerSettings.defaults();
        var settings = new PlannerSettings("", "", persistent ? "persistent" : "cli", defaults.startupTimeout(),
                defaults.shutdownTimeout(), 65536, 1048576, 10);
        return new PlannerCli<>(executable, temporary.resolve("graph"), settings, () -> true, checks, System::nanoTime, starter);
    }

    @ParameterizedTest @ValueSource(booleans = {true, false})
    void exact64KiBInputReachesNativeProcessAndOneExtraByteNeverTakesASeat(boolean persistent) throws Exception {
        Path executable = program("while True:\n"
                + "    data = sys.stdin.buffer.readline() if persistent else sys.stdin.buffer.read()\n"
                + "    if not data: break\n"
                + "    (root / 'received').write_text(str(len(data) - (1 if persistent else 0)))\n"
                + "    print('{\"ok\":true}', flush=True)\n"
                + "    if not persistent: break\n");
        try (var planner = planner(executable, persistent, null, CHECKS)) {
            ready(planner);
            assertEquals(65536, inputAtLimit().length);
            assertEquals(1, planner.run(inputAtLimit()));
            once(planner, 1);
            assertEquals("65536", Files.readString(temporary.resolve("received")));
            assertThrows(IOException.class, () -> planner.run(Arrays.copyOf(inputAtLimit(), 65537)));
            assertEquals(1, events(planner, "ADMITTED", 1).size(), "Oversize input is rejected before capacity or native I/O");
            assertEquals(1, Files.readAllLines(temporary.resolve("starts")).size());
        }
    }

    @ParameterizedTest @ValueSource(booleans = {true, false})
    void exact1MiBOutputSucceedsButOneExtraByteNeverReachesResultChecks(boolean persistent) throws Exception {
        for (int extra : new int[] {0, 1}) {
            Files.deleteIfExists(temporary.resolve("starts"));
            Path executable = program("data = sys.stdin.buffer.readline() if persistent else sys.stdin.buffer.read()\n"
                    + "prefix = b'{\"ok\":true,\"padding\":\"'\n"
                    + "suffix = b'\"}'\n"
                    + "frame = prefix + b'x' * (1048576 + " + extra + " - len(prefix) - len(suffix)) + suffix\n"
                    + "os.write(1, frame + (b'\\n' if persistent else b''))\n"
                    + "if persistent: time.sleep(30)\n");
            var checked = new java.util.concurrent.atomic.AtomicInteger();
            var checks = new ExecutionChecks<Integer>() {
                public void ready(JsonNode envelope) {}
                public Integer result(JsonNode response, JsonNode request) throws IOException {
                    checked.incrementAndGet(); return CHECKS.result(response, request);
                }
            };
            try (var planner = planner(executable, persistent, null, checks)) {
                ready(planner);
                if (extra == 0) assertEquals(1, planner.run(REQUEST));
                else assertThrows(IOException.class, () -> planner.run(REQUEST));
                assertEquals(extra == 0 ? 1 : 0, checked.get());
                once(planner, 1);
            }
            assertProcessesStopped();
        }
    }

    @ParameterizedTest @ValueSource(ints = {0, 1})
    void handshakeAcceptsExactly1MiBButRejectsOneExtraByteBeforeReadyChecks(int extra) throws Exception {
        Path executable = program("prefix = b'{\"graph_version\":\"test\",\"padding\":\"'\n"
                + "suffix = b'\"}'\n"
                + "frame = prefix + b'x' * (1048576 + " + extra + " - len(prefix) - len(suffix)) + suffix\n"
                + "sys.stdout.buffer.write(frame + b'\\n')\n"
                + "sys.stdout.buffer.flush()",
                "while True:\n"
                + "    if not sys.stdin.buffer.readline(): break\n"
                + "    print('{\"ok\":true}', flush=True)\n");
        var checked = new java.util.concurrent.atomic.AtomicInteger();
        var checks = new ExecutionChecks<Integer>() {
            public void ready(JsonNode envelope) {
                assertEquals("test", envelope.path("graph_version").stringValue());
                checked.incrementAndGet();
            }
            public Integer result(JsonNode response, JsonNode request) throws IOException {
                return CHECKS.result(response, request);
            }
        };
        try (var planner = planner(executable, true, null, checks)) {
            if (extra == 0) {
                ready(planner);
                assertEquals(1, checked.get());
                assertNotNull(planner.status().handshakeMs());
                assertEquals(1, planner.run(REQUEST));
                once(planner, 1);
            } else {
                planner.start();
                await(() -> planner.status().state() == PlannerCli.State.RECOVERING);
                assertFalse(planner.available());
                assertNull(planner.status().handshakeMs());
                assertEquals(0, checked.get(), "Oversize handshake must not reach protocol validation or READY");
                assertThrows(PlannerTransport.UnavailableException.class, () -> planner.run(REQUEST));
                var rejected = planner.eventsAfter(0);
                assertEquals(1, rejected.size(), "Unavailable observation must be recorded without admission");
                assertEquals("REJECTED", rejected.get(0).action());
                assertEquals("unavailable", rejected.get(0).outcome());
                assertEquals(0, rejected.get(0).leaseId());
                assertEquals(0, rejected.get(0).occupied());
                assertEquals(1, planner.metrics().rejections());
            }
        }
        assertProcessesStopped();
    }

    @ParameterizedTest @ValueSource(booleans = {true, false})
    void realBlockedStdinTimesOutAndConfirmsProcessTreeAndCommunicationExit(boolean persistent) throws Exception {
        Path executable = program(fullPipe()
                + "import subprocess\n"
                + "child = subprocess.Popen(['/bin/sleep', '30'])\n"
                + "(root / 'tree').write_text(str(os.getpid()) + '\\n' + str(child.pid))\n"
                + "time.sleep(30)\n");
        try (var planner = blockedPipePlanner(executable, persistent)) {
            ready(planner);
            long started = System.nanoTime();
            var result = call(() -> planner.run(inputAtLimit()));
            assertFullPipe();
            marker("tree");
            var failure = assertThrows(ExecutionException.class, () -> result.get(6, TimeUnit.SECONDS));
            assertInstanceOf(TimeoutException.class, failure.getCause());
            long elapsed = System.nanoTime() - started;
            assertTrue(elapsed >= TimeUnit.MILLISECONDS.toNanos(4900) && elapsed < TimeUnit.MILLISECONDS.toNanos(5800));
            System.out.printf("fault-blocked-stdin mode=%s response_ms=%.3f%n", persistent ? "persistent" : "cli", elapsed / 1_000_000.0);
            once(planner, 1); // Release is observable only after actual I/O task exit, not Future cancellation.
            for (String pid : Files.readAllLines(temporary.resolve("tree")))
                assertFalse(ProcessHandle.of(Long.parseLong(pid)).map(ProcessHandle::isAlive).orElse(false), "Entire process tree must exit");
            assertEquals("timeout", events(planner, "FINISHED", 1).get(0).outcome());
        }
    }

    @ParameterizedTest @ValueSource(booleans = {true, false})
    void uninterruptibleCommunicationKeepsSeatUntilActualExitWarnsAndThenRecovers(boolean persistent) throws Exception {
        Path executable = program("while True:\n"
                + "    data = sys.stdin.buffer.readline() if persistent else sys.stdin.buffer.read()\n"
                + "    if not data: break\n"
                + "    print('{\"ok\":true}', flush=True)\n"
                + "    if not persistent: break\n");
        var entered = new CountDownLatch(1);
        var interrupted = new CountDownLatch(1);
        var exit = new CountDownLatch(1);
        var alarm = new CountDownLatch(1);
        var alarms = new java.util.concurrent.atomic.AtomicInteger();
        var alarmNanos = new java.util.concurrent.atomic.AtomicLong();
        var exitedNanos = new java.util.concurrent.atomic.AtomicLong();
        var checked = new java.util.concurrent.atomic.AtomicInteger();
        var checks = new ExecutionChecks<Integer>() {
            public void ready(JsonNode envelope) {}
            public Integer result(JsonNode response, JsonNode request) throws IOException {
                if (checked.incrementAndGet() == 1) {
                    entered.countDown();
                    for (;;) {
                        try { exit.await(); break; }
                        catch (InterruptedException ignored) { interrupted.countDown(); }
                    }
                    exitedNanos.set(System.nanoTime());
                }
                return CHECKS.result(response, request);
            }
        };
        var logger = (ch.qos.logback.classic.Logger) org.slf4j.LoggerFactory.getLogger(PlannerCli.class);
        var appender = new ch.qos.logback.core.AppenderBase<ch.qos.logback.classic.spi.ILoggingEvent>() {
            protected void append(ch.qos.logback.classic.spi.ILoggingEvent event) {
                if (event.getFormattedMessage().contains("lifecycle=cleanup_unconfirmed")) {
                    alarms.incrementAndGet(); alarmNanos.compareAndSet(0, System.nanoTime()); alarm.countDown();
                }
            }
        };
        appender.start(); logger.addAppender(appender);
        var planner = planner(executable, persistent, null, checks);
        try {
            ready(planner);
            var result = new FutureTask<>(() -> planner.run(REQUEST));
            var caller = new Thread(result);
            caller.start();
            assertTrue(entered.await(2, TimeUnit.SECONDS));
            var waiter = call(() -> planner.run(REQUEST));
            events(planner, "ADMITTED", 2);
            long cancelled = System.nanoTime();
            caller.interrupt();
            assertInstanceOf(InterruptedException.class,
                    assertThrows(ExecutionException.class, () -> result.get(1, TimeUnit.SECONDS)).getCause());
            assertInstanceOf(PlannerTransport.UnavailableException.class,
                    assertThrows(ExecutionException.class, () -> waiter.get(1, TimeUnit.SECONDS)).getCause());
            assertTrue(interrupted.await(1, TimeUnit.SECONDS));
            assertTrue(alarm.await(2, TimeUnit.SECONDS));
            assertTrue(alarmNanos.get() - cancelled >= TimeUnit.SECONDS.toNanos(1));
            System.out.printf("fault-communication-quarantine mode=%s alarm_after_cancel_ms=%.3f%n",
                    persistent ? "persistent" : "cli", (alarmNanos.get() - cancelled) / 1_000_000.0);
            assertProcessesStopped();
            assertEquals(1, Files.readAllLines(temporary.resolve("starts")).size());
            var held = events(planner, "RELEASED", 1);
            assertEquals(1, held.size());
            assertEquals(1, held.get(0).occupied());
            assertEquals(1, held.get(0).executing());
            assertEquals(0, exitedNanos.get(), "Cancelled Future/response does not mean communication has exited");
            planner.start(); // Neither active retry nor health reads may replace the quarantined worker.
            if (persistent) assertEquals(PlannerCli.State.CLEANING, planner.status().state());
            exit.countDown();
            once(planner, 2);
            var activeRelease = events(planner, "RELEASED", 2).stream().filter(e -> e.leaseId() == 1).findFirst().orElseThrow();
            assertTrue(activeRelease.nanoTime() >= exitedNanos.get());
            ready(planner);
            assertEquals(1, planner.run(REQUEST));
            once(planner, 3);
            assertEquals(2, checked.get(), "No old queued request may be replayed");
            assertEquals(1, alarms.get(), "Warn once per quarantined cleanup");
        } finally {
            exit.countDown(); planner.close();
            logger.detachAppender(appender); appender.stop();
        }
    }

    @ParameterizedTest @ValueSource(booleans = {true, false})
    void expiredWaiterKeepsTimeoutWhenFaultCleanupWinsItsWakeup(boolean persistent) throws Exception {
        Path executable = program("while True:\n"
                + "    data = sys.stdin.buffer.readline() if persistent else sys.stdin.buffer.read()\n"
                + "    if not data: break\n"
                + "    print('{\"ok\":true}', flush=True)\n"
                + "    if not persistent: break\n");
        var entered = new CountDownLatch(1);
        var release = new CountDownLatch(1);
        var offset = new java.util.concurrent.atomic.AtomicLong();
        var checks = new ExecutionChecks<Integer>() {
            public void ready(JsonNode envelope) {}
            public Integer result(JsonNode response, JsonNode request) throws IOException {
                entered.countDown();
                try { release.await(); } catch (InterruptedException failure) { throw new IOException(failure); }
                return 1;
            }
        };
        var defaults = PlannerSettings.defaults();
        var settings = new PlannerSettings("", "", persistent ? "persistent" : "cli", defaults.startupTimeout(),
                defaults.shutdownTimeout(), 65536, 1048576, 10);
        try (var planner = new PlannerCli<>(executable, temporary.resolve("graph"), settings, () -> true, checks,
                () -> System.nanoTime() + offset.get())) {
            ready(planner);
            var first = call(() -> planner.run(REQUEST));
            assertTrue(entered.await(2, TimeUnit.SECONDS));
            var queued = call(() -> planner.run(REQUEST));
            events(planner, "ADMITTED", 2);
            offset.set(TimeUnit.SECONDS.toNanos(6)); // Waiter remains in its real timed wait until cleanup notifies it.
            release.countDown();
            for (var result : List.of(first, queued))
                assertInstanceOf(TimeoutException.class,
                        assertThrows(ExecutionException.class, () -> result.get(2, TimeUnit.SECONDS)).getCause());
            once(planner, 2);
            assertTrue(events(planner, "FINISHED", 2).stream().allMatch(e -> e.outcome().equals("timeout")));
            assertEquals(1, events(planner, "STARTED", 1).size());
        } finally { release.countDown(); }
    }

    @ParameterizedTest @ValueSource(booleans = {true, false})
    void lateProcessPublicationDuringCloseMustStillBeTerminatedBeforeFinalRelease(boolean persistent) throws Exception {
        Path executable = program("time.sleep(30)\n");
        var entered = new CountDownLatch(1);
        var publish = new CountDownLatch(1);
        var nativeProcess = new java.util.concurrent.atomic.AtomicReference<Process>();
        var settings = new PlannerSettings("", "", persistent ? "persistent" : "cli", java.time.Duration.ofMillis(100),
                java.time.Duration.ofMillis(150), 65536, 1048576, 10);
        var planner = new PlannerCli<>(executable, temporary.resolve("graph"), settings, () -> true, CHECKS,
                System::nanoTime, resident -> {
                    entered.countDown();
                    for (;;) {
                        try { publish.await(); break; }
                        catch (InterruptedException ignored) { /* Model delayed OS launch completion, not Future completion. */ }
                    }
                    Process process = resident ? PlannerProcessGroup.startServe(executable, temporary.resolve("graph"))
                            : PlannerProcessGroup.start(executable, temporary.resolve("graph"));
                    nativeProcess.set(process);
                    return process;
                });
        try {
            FutureTask<Integer> result = null;
            if (persistent) planner.start();
            else result = call(() -> planner.run(REQUEST));
            assertTrue(entered.await(2, TimeUnit.SECONDS));
            planner.close();
            assertEquals(PlannerCli.State.CLOSING, planner.status().state(), "A null process snapshot is not final while a launcher task can still publish");
            assertNull(nativeProcess.get());
            assertTrue(planner.eventsAfter(0).stream().noneMatch(e -> e.action().equals("RELEASED")));
            publish.countDown();
            await(() -> planner.status().state() == PlannerCli.State.CLOSED);
            assertNotNull(nativeProcess.get());
            assertFalse(nativeProcess.get().isAlive(), "The late-published process must be killed, not forgotten behind an earlier null snapshot");
            if (result != null) {
                var completed = result;
                assertThrows(ExecutionException.class, () -> completed.get(1, TimeUnit.SECONDS));
                once(planner, 1);
            }
        } finally {
            publish.countDown(); planner.close();
            if (nativeProcess.get() != null) nativeProcess.get().destroyForcibly();
        }
    }

    @org.junit.jupiter.api.Test
    void successfulCliResultStillQuarantinesWhenResourceExitCannotBeConfirmedForOneSecond() throws Exception {
        Path executable = program("import subprocess\n"
                + "sys.stdin.buffer.read()\n"
                + "child = subprocess.Popen(['/bin/sleep', '30'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
                + "(root / 'child').write_text(str(child.pid))\n"
                + "print('{\"ok\":true}', flush=True)\n");
        var stopEntered = new CountDownLatch(1);
        var allowConfirmation = new CountDownLatch(1);
        var alarm = new CountDownLatch(1);
        var launches = new java.util.concurrent.atomic.AtomicInteger();
        var logger = (ch.qos.logback.classic.Logger) org.slf4j.LoggerFactory.getLogger(PlannerCli.class);
        var appender = new ch.qos.logback.core.AppenderBase<ch.qos.logback.classic.spi.ILoggingEvent>() {
            protected void append(ch.qos.logback.classic.spi.ILoggingEvent event) {
                if (event.getFormattedMessage().contains("lifecycle=cleanup_unconfirmed")) alarm.countDown();
            }
        };
        appender.start(); logger.addAppender(appender);
        var planner = planner(executable, false, resident -> {
            Process process = PlannerProcessGroup.start(executable, temporary.resolve("graph"));
            if (launches.incrementAndGet() != 1) return process;
            return new HeldTermination(process, stopEntered, allowConfirmation) {
                public boolean isAlive() {
                    stopEntered.countDown();
                    for (;;) {
                        try { allowConfirmation.await(); break; }
                        catch (InterruptedException ignored) { }
                    }
                    return delegate.isAlive();
                }
            };
        }, CHECKS);
        try {
            assertEquals(1, planner.run(REQUEST));
            assertTrue(stopEntered.await(1, TimeUnit.SECONDS));
            var queued = call(() -> planner.run(REQUEST));
            events(planner, "ADMITTED", 2);
            assertTrue(alarm.await(2, TimeUnit.SECONDS));
            assertFalse(planner.available(), "A successful response does not imply safe resource cleanup");
            assertEquals(PlannerCli.State.CLEANING, planner.status().state());
            assertInstanceOf(PlannerTransport.UnavailableException.class,
                    assertThrows(ExecutionException.class, () -> queued.get(1, TimeUnit.SECONDS)).getCause());
            assertThrows(PlannerTransport.UnavailableException.class, () -> planner.run(REQUEST));
            assertEquals(1, launches.get());
            assertEquals(1, events(planner, "RELEASED", 1).get(0).occupied());
            allowConfirmation.countDown();
            once(planner, 2);
            long child = Long.parseLong(Files.readString(temporary.resolve("child")));
            assertFalse(ProcessHandle.of(child).map(ProcessHandle::isAlive).orElse(false));
            assertEquals(1, planner.run(REQUEST));
            once(planner, 3);
        } finally {
            allowConfirmation.countDown(); planner.close();
            logger.detachAppender(appender); appender.stop();
        }
    }

    @org.junit.jupiter.api.Test
    void cancellationAndFaultCleanupAgreeOnEachLeaseTerminalWinner() throws Exception {
        Path executable = program("sys.stdin.buffer.read()\nprint('{\"ok\":true}', flush=True)\n");
        record Gate(CountDownLatch entered, CountDownLatch release) {}
        var gate = new java.util.concurrent.atomic.AtomicReference<Gate>();
        var checks = new ExecutionChecks<Integer>() {
            public void ready(JsonNode envelope) {}
            public Integer result(JsonNode response, JsonNode request) throws IOException {
                Gate current = gate.get(); current.entered().countDown();
                try { current.release().await(); } catch (InterruptedException failure) { throw new IOException(failure); }
                throw new IOException("Controlled result rejection");
            }
        };
        try (var planner = planner(executable, false, null, checks)) {
            for (int round = 0; round < 32; round++) {
                long cursor = planner.eventsAfter(0).stream().mapToLong(PlannerCli.ExecutionEvent::sequence).max().orElse(0);
                var current = new Gate(new CountDownLatch(1), new CountDownLatch(1)); gate.set(current);
                var first = call(() -> planner.run(REQUEST));
                try {
                    assertTrue(current.entered().await(2, TimeUnit.SECONDS));
                    var second = new FutureTask<>(() -> planner.run(REQUEST));
                    var waiter = new Thread(second); waiter.start();
                    await(() -> planner.eventsAfter(cursor).stream().filter(e -> e.action().equals("ADMITTED")).count() == 2);
                    var race = new CyclicBarrier(3);
                    var failure = call(() -> { race.await(); current.release().countDown(); return null; });
                    var cancellation = call(() -> { race.await(); waiter.interrupt(); return null; });
                    race.await(1, TimeUnit.SECONDS);
                    failure.get(1, TimeUnit.SECONDS); cancellation.get(1, TimeUnit.SECONDS);
                    assertInstanceOf(IOException.class, assertThrows(ExecutionException.class, () -> first.get(2, TimeUnit.SECONDS)).getCause());
                    Throwable terminal = assertThrows(ExecutionException.class, () -> second.get(2, TimeUnit.SECONDS)).getCause();
                    await(() -> planner.eventsAfter(cursor).stream().filter(e -> e.action().equals("RELEASED")).count() == 2);
                    var history = planner.eventsAfter(cursor);
                    long waiterId = history.stream().filter(e -> e.action().equals("ADMITTED")).mapToLong(PlannerCli.ExecutionEvent::leaseId).max().orElseThrow();
                    var finished = history.stream().filter(e -> e.action().equals("FINISHED") && e.leaseId() == waiterId).toList();
                    assertEquals(1, finished.size());
                    String expected = terminal instanceof InterruptedException ? "cancelled"
                            : terminal instanceof TimeoutException ? "timeout" : "unavailable";
                    assertEquals(expected, finished.get(0).outcome(), "The public exception and terminal event must have one winner");
                    assertTrue(history.stream().noneMatch(e -> e.leaseId() == waiterId && e.action().equals("STARTED")
                            && e.sequence() > finished.get(0).sequence()), "A terminal waiter cannot later acquire execution");
                } finally { current.release().countDown(); }
            }
        }
    }

    @org.junit.jupiter.api.Test
    void faultTerminalWinnerIsNotOverwrittenByAnAlreadyInterruptedWaiter() throws Exception {
        Path executable = program("sys.stdin.buffer.read()\nprint('{\"ok\":true}', flush=True)\n");
        var entered = new CountDownLatch(1);
        var reject = new CountDownLatch(1);
        var clearing = new CountDownLatch(1);
        var clear = new CountDownLatch(1);
        var armed = new java.util.concurrent.atomic.AtomicBoolean();
        var owner = new java.util.concurrent.atomic.AtomicReference<Thread>();
        var checks = new ExecutionChecks<Integer>() {
            public void ready(JsonNode envelope) {}
            public Integer result(JsonNode response, JsonNode request) throws IOException {
                entered.countDown();
                try { reject.await(); } catch (InterruptedException failure) { throw new IOException(failure); }
                throw new IOException("Controlled result rejection");
            }
        };
        var defaults = PlannerSettings.defaults();
        var settings = new PlannerSettings("", "", "cli", defaults.startupTimeout(), defaults.shutdownTimeout(), 65536, 1048576, 10);
        java.util.function.LongSupplier clock = () -> {
            if (armed.get() && Thread.currentThread() == owner.get()) {
                clearing.countDown();
                try { clear.await(); } catch (InterruptedException failure) { throw new AssertionError(failure); }
            }
            return System.nanoTime();
        };
        var planner = new PlannerCli<>(executable, temporary.resolve("graph"), settings, () -> true, checks, clock);
        try {
            var first = new FutureTask<>(() -> planner.run(REQUEST));
            var caller = new Thread(first); owner.set(caller); caller.start();
            assertTrue(entered.await(2, TimeUnit.SECONDS));
            await(() -> caller.getState() == Thread.State.TIMED_WAITING); // Caller is now awaiting the external validator, not sampling its budget.
            var second = new FutureTask<>(() -> planner.run(REQUEST));
            var waiter = new Thread(second); waiter.start();
            events(planner, "ADMITTED", 2);
            armed.set(true); reject.countDown();
            assertTrue(clearing.await(1, TimeUnit.SECONDS)); // Clock seam holds fault cleanup's queue transition.
            waiter.interrupt();
            await(() -> waiter.getState() == Thread.State.BLOCKED);
            clear.countDown();
            assertInstanceOf(IOException.class, assertThrows(ExecutionException.class, () -> first.get(2, TimeUnit.SECONDS)).getCause());
            assertInstanceOf(PlannerTransport.UnavailableException.class,
                    assertThrows(ExecutionException.class, () -> second.get(2, TimeUnit.SECONDS)).getCause());
            once(planner, 2);
            assertEquals("unavailable", events(planner, "FINISHED", 2).stream().filter(e -> e.leaseId() == 2).findFirst().orElseThrow().outcome());
        } finally { reject.countDown(); clear.countDown(); planner.close(); }
    }

    private static class HeldTermination extends Process {
        final Process delegate;
        final CountDownLatch entered;
        final CountDownLatch release;
        HeldTermination(Process delegate, CountDownLatch entered, CountDownLatch release) {
            this.delegate = delegate; this.entered = entered; this.release = release;
        }
        public java.io.OutputStream getOutputStream() { return delegate.getOutputStream(); }
        public java.io.InputStream getInputStream() { return delegate.getInputStream(); }
        public java.io.InputStream getErrorStream() { return delegate.getErrorStream(); }
        public int waitFor() throws InterruptedException { return delegate.waitFor(); }
        public boolean waitFor(long timeout, TimeUnit unit) throws InterruptedException { return delegate.waitFor(timeout, unit); }
        public int exitValue() { return delegate.exitValue(); }
        public boolean isAlive() { return delegate.isAlive(); }
        public long pid() { return delegate.pid(); }
        public java.util.stream.Stream<ProcessHandle> descendants() { return delegate.descendants(); }
        public void destroy() { destroyForcibly(); }
        public Process destroyForcibly() {
            entered.countDown();
            boolean interrupted = false;
            for (;;) {
                try { release.await(); break; }
                catch (InterruptedException ignored) { interrupted = true; }
            }
            if (interrupted) Thread.currentThread().interrupt();
            delegate.destroyForcibly();
            return this;
        }
    }

    @ParameterizedTest @ValueSource(booleans = {true, false})
    void blockedTerminationCannotBlockResponseOrOneSecondQuarantineAlarm(boolean persistent) throws Exception {
        Path executable = program("sys.stdin.buffer.readline() if persistent else sys.stdin.buffer.read()\n"
                + "while True: os.write(1, b'x' * 8192)\n");
        var stopEntered = new CountDownLatch(1);
        var allowStop = new CountDownLatch(1);
        var alarm = new CountDownLatch(1);
        var alarmNanos = new java.util.concurrent.atomic.AtomicLong();
        var logger = (ch.qos.logback.classic.Logger) org.slf4j.LoggerFactory.getLogger(PlannerCli.class);
        var appender = new ch.qos.logback.core.AppenderBase<ch.qos.logback.classic.spi.ILoggingEvent>() {
            protected void append(ch.qos.logback.classic.spi.ILoggingEvent event) {
                if (event.getFormattedMessage().contains("lifecycle=cleanup_unconfirmed")) {
                    alarmNanos.compareAndSet(0, System.nanoTime()); alarm.countDown();
                }
            }
        };
        appender.start(); logger.addAppender(appender);
        var launched = new CopyOnWriteArrayList<Process>();
        var planner = planner(executable, persistent, resident -> {
            Process process = resident ? PlannerProcessGroup.startServe(executable, temporary.resolve("graph"))
                    : PlannerProcessGroup.start(executable, temporary.resolve("graph"));
            launched.add(process);
            return launched.size() == 1 ? new HeldTermination(process, stopEntered, allowStop) : process;
        }, CHECKS);
        try {
            ready(planner);
            long started = System.nanoTime();
            var result = call(() -> planner.run(REQUEST));
            var failure = assertThrows(ExecutionException.class, () -> result.get(2, TimeUnit.SECONDS));
            assertInstanceOf(IOException.class, failure.getCause());
            assertTrue(stopEntered.await(1, TimeUnit.SECONDS));
            assertTrue(alarm.await(2, TimeUnit.SECONDS), "Independent supervisor must warn even when termination itself does not return");
            assertTrue(alarmNanos.get() - started >= TimeUnit.SECONDS.toNanos(1), "Actual elapsed time, not an injected clock");
            System.out.printf("fault-blocked-termination mode=%s alarm_after_request_ms=%.3f%n",
                    persistent ? "persistent" : "cli", (alarmNanos.get() - started) / 1_000_000.0);
            assertEquals(1, launched.size(), "No replacement before cleanup confirmation");
            assertFalse(planner.available(), "Quarantine must close admission, including CLI");
            assertEquals(PlannerCli.State.CLEANING, planner.status().state());
            assertThrows(PlannerTransport.UnavailableException.class, () -> planner.run(REQUEST));
            assertEquals(1, events(planner, "ADMITTED", 1).size(), "A caller during cleanup must explicitly retry later, not queue across recovery");
            assertTrue(planner.eventsAfter(0).stream().noneMatch(e -> e.action().equals("RELEASED")));
            if (persistent) assertEquals(PlannerCli.State.CLEANING, planner.status().state());
            allowStop.countDown();
            once(planner, 1);
            assertFalse(launched.get(0).isAlive());
            // Deliberately replace the fault fixture only after confirmed cleanup.
            Files.writeString(executable, "#!/usr/bin/python3\nimport sys\n"
                    + "persistent = '--serve' in sys.argv\n"
                    + "if persistent: print('{\"graph_version\":\"test\"}', flush=True)\n"
                    + "while True:\n"
                    + "    data = sys.stdin.buffer.readline() if persistent else sys.stdin.buffer.read()\n"
                    + "    if not data: break\n"
                    + "    print('{\"ok\":true}', flush=True)\n"
                    + "    if not persistent: break\n");
            ready(planner);
            assertEquals(1, planner.run(REQUEST));
            once(planner, 2);
        } finally {
            allowStop.countDown();
            planner.close();
            launched.forEach(Process::destroyForcibly);
            logger.detachAppender(appender); appender.stop();
        }
    }

    @ParameterizedTest @ValueSource(booleans = {true, false})
    void inFlightCrashEndsAllNineWaitersOnceWithoutCrossRecoveryReplay(boolean persistent) throws Exception {
        Path executable = program("while True:\n"
                + "    data = sys.stdin.buffer.readline() if persistent else sys.stdin.buffer.read()\n"
                + "    if not data: break\n"
                + "    with (root / 'sent').open('a') as f: f.write('sent\\n')\n"
                + "    if not (root / 'crashed').exists():\n"
                + "        (root / 'entered').touch()\n"
                + "        while not (root / 'crash').exists(): time.sleep(0.005)\n"
                + "        (root / 'crashed').touch()\n"
                + "        os._exit(17)\n"
                + "    print('{\"ok\":true}', flush=True)\n"
                + "    if not persistent: break\n");
        try (var planner = new PlannerCli<>(executable, temporary.resolve("graph"), persistent, () -> true, CHECKS)) {
            ready(planner);
            long started = System.nanoTime();
            var requests = new ArrayList<FutureTask<Integer>>();
            requests.add(call(() -> planner.run(REQUEST)));
            marker("entered");
            for (int i = 0; i < 9; i++) {
                requests.add(call(() -> planner.run(REQUEST)));
                events(planner, "ADMITTED", i + 2);
            }
            release("crash");
            for (var request : requests) {
                var error = assertThrows(ExecutionException.class, () -> request.get(2, TimeUnit.SECONDS));
                assertInstanceOf(IOException.class, error.getCause());
            }
            assertTrue(System.nanoTime() - started < TimeUnit.SECONDS.toNanos(5));
            once(planner, 10);
            ready(planner);
            assertEquals(1, Files.readAllLines(temporary.resolve("sent")).size(), "Never resend failed or queued requests");
            assertEquals(persistent ? 2 : 1, Files.readAllLines(temporary.resolve("starts")).size());
            assertEquals(1, planner.run(REQUEST), "Only an explicit new query may use recovered capacity");
            once(planner, 11);
        } finally { release("crash"); }
    }
}
