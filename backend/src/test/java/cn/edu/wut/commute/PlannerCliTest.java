package cn.edu.wut.commute;

import java.nio.file.Path;
import java.nio.file.Files;
import java.util.concurrent.atomic.AtomicReference;
import java.util.concurrent.TimeoutException;
import org.junit.jupiter.api.io.TempDir;

import org.junit.jupiter.api.Test;
import tools.jackson.databind.JsonNode;

import static org.junit.jupiter.api.Assertions.*;

class PlannerCliTest {
    @TempDir Path temporary;

    private Path hangingProgram(Path marker, boolean child) throws Exception {
        Path program = temporary.resolve("hanging-planner");
        Files.writeString(program, "#!/bin/sh\necho $$ > '" + marker + "'\n"
                + (child ? "sleep 30 &\necho $! >> '" + marker + "'\nwait\n" : "exec sleep 30\n"));
        assertTrue(program.toFile().setExecutable(true));
        return program;
    }

    private void awaitMarker(Path marker, int lines) throws Exception {
        long until = System.nanoTime() + java.util.concurrent.TimeUnit.SECONDS.toNanos(4);
        while (System.nanoTime() < until) {
            if (Files.exists(marker) && Files.readAllLines(marker).size() == lines) return;
            Thread.sleep(10);
        }
        fail("故障进程未进入测试场景");
    }

    @Test
    void interruptTerminatesProcessTreeAndRecoversWithRealPlanner() throws Exception {
        Path marker = temporary.resolve("pids");
        var cli = new TestPlanner(hangingProgram(marker, true), Path.of(RouteHttpTest.dependency("WUT_PLANNER_GRAPH")));
        AtomicReference<Throwable> failure = new AtomicReference<>();
        Thread caller = new Thread(() -> {
            try { cli.departNow("jh_aite", "nh_bohu_zhu"); }
            catch (Throwable e) { failure.set(e); }
        });
        caller.start();
        awaitMarker(marker, 2);
        caller.interrupt();
        caller.join(2500);
        assertFalse(caller.isAlive(), "中断后必须停止等待和 I/O");
        assertInstanceOf(InterruptedException.class, failure.get());
        for (String pid : Files.readAllLines(marker)) assertStopped(Long.parseLong(pid));
        assertEquals("OK", new TestPlanner(Path.of(RouteHttpTest.dependency("WUT_PLANNER_EXE")),
                Path.of(RouteHttpTest.dependency("WUT_PLANNER_GRAPH")))
                .departNow("jh_aite", "nh_bohu_zhu").path("status").asString());
    }

    @Test
    void blockedStdinSharesTheFiveSecondBudgetAndLeavesNoProcess() throws Exception {
        Path marker = temporary.resolve("pid");
        var cli = new TestPlanner(hangingProgram(marker, false), Path.of(RouteHttpTest.dependency("WUT_PLANNER_GRAPH")));
        long start = System.nanoTime();
        assertThrows(TimeoutException.class, () -> cli.run(new byte[64 * 1024]));
        long millis = (System.nanoTime() - start) / 1_000_000;
        assertTrue(millis >= 4900 && millis < 6500, "5 秒覆盖输入阻塞，而不只等待进程退出: " + millis);
        assertStopped(Long.parseLong(Files.readString(marker).trim()));
    }

    private void assertStopped(long pid) throws Exception {
        long until = System.nanoTime() + java.util.concurrent.TimeUnit.SECONDS.toNanos(2);
        while (ProcessHandle.of(pid).map(ProcessHandle::isAlive).orElse(false) && System.nanoTime() < until) Thread.sleep(10);
        assertFalse(ProcessHandle.of(pid).map(ProcessHandle::isAlive).orElse(false), "异步清理必须终止进程");
    }

    @Test
    void requiredRealPlannerUsesCurrentProtocolAndGraph() throws Exception {
        var cli = new TestPlanner(Path.of(RouteHttpTest.dependency("WUT_PLANNER_EXE")),
                Path.of(RouteHttpTest.dependency("WUT_PLANNER_GRAPH")));
        assertTrue(cli.available(), "正式程序和路网必须存在，不能跳过真实验收");
        JsonNode response = cli.departNow("jh_aite", "nh_bohu_zhu");
        assertEquals("0.2", response.path("schema_version").asString());
        assertEquals("campus-mm-0.5", response.at("/data_freshness/graph_version").asString());
        assertEquals("OK", response.path("status").asString());
        assertEquals("jh_aite", response.at("/request_echo/origin/node_id").asString());
        assertEquals("nh_bohu_zhu", response.at("/request_echo/destination/node_id").asString());
        assertTrue(response.path("journeys").isArray());
        assertFalse(response.path("journeys").isEmpty());
    }
}
