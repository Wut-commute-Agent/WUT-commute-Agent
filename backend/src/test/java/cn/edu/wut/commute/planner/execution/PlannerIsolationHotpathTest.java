package cn.edu.wut.commute.planner.execution;

import cn.edu.wut.commute.planner.ExecutionChecks;
import cn.edu.wut.commute.planner.PlannerTransport;
import java.io.IOException;
import java.nio.file.*;
import java.security.Permission;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import tools.jackson.databind.JsonNode;
import static org.junit.jupiter.api.Assertions.*;

/** A separate JVM confines the deprecated test-only OS access observer to this fixture. */
class PlannerIsolationHotpathTest {
    @TempDir Path temporary;

    @Test void successfulExchangesDoNotReadUnrelatedProcessStats() throws Exception { run("hotpath"); }
    @Test void readyEnvelopeWithoutAnIndependentSessionCannotPublishReady() throws Exception { run("unisolated"); }
    @Test void lossOfProcEnumerationRejectsTheNextExchange() throws Exception { run("directory"); }
    @Test void backgroundFullScanFailureQuarantinesTheRunningGeneration() throws Exception { run("scan"); }
    @Test void unreadableWorkerIdentityRejectsTheNextExchange() throws Exception { run("worker-stat"); }
    @Test void isolationLostDuringResultValidationCannotBecomeSuccess() throws Exception { run("final-directory"); }
    @Test void cliHealthRetainsFullEnumeration() throws Exception { run("cli-health"); }

    private void run(String scenario) throws Exception {
        Path output = temporary.resolve(scenario + ".log");
        Process child = new ProcessBuilder(Path.of(System.getProperty("java.home"), "bin/java").toString(),
                "-Djava.security.manager=allow", "-cp", System.getProperty("java.class.path"),
                Fixture.class.getName(), temporary.toString(), scenario)
                .redirectErrorStream(true).redirectOutput(output.toFile()).start();
        try {
            assertTrue(child.waitFor(20, TimeUnit.SECONDS), "Fixture must exit within its bounded window");
            assertEquals(0, child.exitValue(), Files.readString(output));
        } finally { child.destroyForcibly(); }
    }

    @SuppressWarnings("removal")
    public static final class Fixture {
        public static void main(String[] args) throws Exception {
            Path directory = Path.of(args[0]);
            String scenario = args[1];
            Path executable = directory.resolve("worker.py");
            Files.writeString(executable, "#!/usr/bin/python3\nimport ctypes, sys\n"
                    + "ctypes.CDLL(None).prctl(15, b'worker ) ( name', 0, 0, 0)\n"
                    + "print('{\"graph_version\":\"fixture\"}', flush=True)\nfor line in sys.stdin: print('{}', flush=True)\n");
            assertTrue(executable.toFile().setExecutable(true));
            Process unrelated = new ProcessBuilder("/bin/sleep", "30").start();
            var active = new AtomicBoolean();
            var denied = new AtomicBoolean();
            var reads = new AtomicInteger();
            var sampleThread = new AtomicReference<Thread>();
            var sampleFailed = new CountDownLatch(1);
            var roots = new CopyOnWriteArrayList<Process>();
            String unrelatedStat = "/proc/" + unrelated.pid() + "/stat";
            System.setSecurityManager(new SecurityManager() {
                public void checkPermission(Permission permission) { }
                public void checkRead(String file) {
                    if (!active.get()) return;
                    if (file.equals(unrelatedStat)) {
                        if (Thread.currentThread() != sampleThread.get()) reads.incrementAndGet();
                        if (denied.get() && scenario.equals("scan")) {
                            sampleFailed.countDown();
                            throw new SecurityException("Controlled proc stat access loss");
                        }
                    }
                    if (denied.get() && scenario.equals("worker-stat") && roots.stream()
                            .anyMatch(process -> file.equals("/proc/" + process.pid() + "/stat")))
                        throw new SecurityException("Controlled worker identity access loss");
                    if (denied.get() && scenario.endsWith("directory") && file.equals("/proc"))
                        throw new SecurityException("Controlled proc directory access loss");
                }
            });
            var checks = new ExecutionChecks<Integer>() {
                public void ready(JsonNode envelope) { }
                public Integer result(JsonNode response, JsonNode request) {
                    if (scenario.equals("final-directory") && active.get()) denied.set(true);
                    return 1;
                }
            };
            var defaults = PlannerSettings.defaults();
            var settings = new PlannerSettings("", "", scenario.equals("cli-health") ? "cli" : "persistent",
                    defaults.startupTimeout(), defaults.shutdownTimeout(), 65536, 1048576, 10);
            var planner = new PlannerCli<>(executable, directory.resolve("graph"), settings,
                    () -> true, checks, System::nanoTime, resident -> {
                        Process process = scenario.equals("unisolated")
                                ? new ProcessBuilder(executable.toString()).start()
                                : PlannerProcessGroup.startServe(executable, directory.resolve("graph"));
                        roots.add(process);
                        return process;
                    }, PlannerProcessGroup::probeExecutable, processes -> {
                        sampleThread.set(Thread.currentThread());
                        return PlannerResourceSampler.sample(processes);
                    });
            try {
                planner.start();
                if (scenario.equals("cli-health")) {
                    active.set(true);
                    assertTrue(planner.available());
                    assertTrue(planner.status().ready());
                    assertEquals(2, reads.get(), "Both CLI health boundaries must retain the complete scan");
                    return;
                }
                if (scenario.equals("unisolated")) {
                    await(() -> planner.available() || (planner.status().state() != PlannerCli.State.STARTING
                            && planner.status().state() != PlannerCli.State.NEW));
                    assertFalse(planner.available(), "A valid envelope cannot substitute for actual session isolation");
                    assertThrows(PlannerTransport.UnavailableException.class, () -> planner.run("{}".getBytes()));
                    return;
                }
                await(planner::available);
                active.set(true);
                if (scenario.equals("final-directory")) {
                    assertThrows(PlannerTransport.UnavailableException.class, () -> planner.run("{}".getBytes()));
                    assertFalse(planner.available());
                    assertEquals(0, planner.metrics().outcomes().get("success"));
                    return;
                }
                assertEquals(1, planner.run("{}".getBytes()));
                assertEquals(1, planner.run("{}".getBytes()));
                assertEquals(1, planner.run("{}".getBytes()));
                if (scenario.equals("hotpath")) {
                    assertEquals(0, reads.get(), "Resident exchanges must not inspect an unrelated non-session process");
                } else {
                    denied.set(true);
                    if (scenario.equals("scan")) {
                        assertTrue(sampleFailed.await(3, TimeUnit.SECONDS), "Periodic real full scan must discover access loss");
                        await(() -> !planner.available());
                    }
                    assertThrows(PlannerTransport.UnavailableException.class, () -> planner.run("{}".getBytes()));
                    assertFalse(planner.available(), "Failed isolation must prevent generation reuse");
                    assertEquals(3, planner.metrics().outcomes().get("success"));
                }
            } finally {
                denied.set(false);
                active.set(false);
                planner.close();
                roots.forEach(Process::destroyForcibly);
                unrelated.destroyForcibly();
                assertTrue(unrelated.waitFor(2, TimeUnit.SECONDS));
                assertTrue(roots.stream().noneMatch(Process::isAlive));
                System.setSecurityManager(null);
            }
        }
        private static void await(java.util.function.BooleanSupplier condition) throws Exception {
            long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(4);
            while (!condition.getAsBoolean() && System.nanoTime() < deadline) Thread.sleep(2);
            assertTrue(condition.getAsBoolean(), "Controlled condition not reached");
        }
    }
}
