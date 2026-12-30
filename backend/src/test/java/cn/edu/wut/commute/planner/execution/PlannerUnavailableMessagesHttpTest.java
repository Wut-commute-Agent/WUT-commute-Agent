package cn.edu.wut.commute.planner.execution;

import cn.edu.wut.commute.CommuteBrainApplication;
import cn.edu.wut.commute.catalog.PlaceCatalog;
import cn.edu.wut.commute.planner.PlannerResultValidator;
import java.io.*;
import java.net.URI;
import java.net.http.*;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.function.BooleanSupplier;
import java.util.stream.Stream;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.SpringApplication;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.core.env.MapPropertySource;
import tools.jackson.databind.json.JsonMapper;
import static org.junit.jupiter.api.Assertions.*;

/** Real HTTP and native process I/O; only OS cleanup confirmation is held at a controlled gate. */
class PlannerUnavailableMessagesHttpTest {
    private static final HttpClient HTTP = HttpClient.newHttpClient();
    private static final JsonMapper JSON = JsonMapper.builder().build();
    private static final String LEGACY = "{\"origin\":\"鉴湖主楼\",\"destination\":\"博学主楼\"}";
    private static final String MANUAL = "{\"originId\":\"jh_aite\",\"destinationId\":\"nh_bohu_zhu\",\"timeMode\":\"depart_now\"}";
    @TempDir Path temporary;

    private static HttpRequest request(ConfigurableApplicationContext context, String path, String body) {
        var builder = HttpRequest.newBuilder(URI.create("http://localhost:"
                + context.getEnvironment().getProperty("local.server.port") + path));
        return body == null ? builder.GET().build() : builder.header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(body)).build();
    }

    private static void await(BooleanSupplier condition) throws Exception {
        long until = System.nanoTime() + TimeUnit.SECONDS.toNanos(5);
        while (!condition.getAsBoolean() && System.nanoTime() < until) Thread.sleep(2);
        assertTrue(condition.getAsBoolean(), "Controlled condition not reached");
    }

    private static void assertUnavailable(HttpResponse<String> response, String message) {
        assertEquals(503, response.statusCode());
        var body = JSON.readTree(response.body());
        assertEquals(Set.of("status", "code", "message", "requestId", "error"), Set.copyOf(body.propertyNames()));
        assertEquals("ERROR", body.path("status").asString());
        assertEquals("PLANNER_UNAVAILABLE", body.path("code").asString());
        assertEquals(message, body.path("message").asString());
        assertTrue(body.path("requestId").isString());
        UUID.fromString(body.path("requestId").asString());
        assertEquals(body.path("requestId").asString(), response.headers().firstValue("X-Request-Id").orElseThrow());
        assertEquals(Set.of("code", "message"), Set.copyOf(body.path("error").propertyNames()));
        assertEquals(body.path("code"), body.at("/error/code"));
        assertEquals(body.path("message"), body.at("/error/message"));
    }

    private static void assertBoth(ConfigurableApplicationContext context, String message) throws Exception {
        assertUnavailable(HTTP.send(request(context, "/api/route-queries", LEGACY), HttpResponse.BodyHandlers.ofString()), message);
        assertUnavailable(HTTP.send(request(context, "/api/v1/route-queries", MANUAL), HttpResponse.BodyHandlers.ofString()), message);
        // Legacy readiness remains a generic compatibility check, not a new lifecycle API.
        assertUnavailable(HTTP.send(request(context, "/api/route-queries/readiness", null), HttpResponse.BodyHandlers.ofString()),
                "规划服务或数据不可用");
    }

    @Test void crashCleanupBackoffAndRestartHandshakeAllReportRecoveryThroughBothHttpEntrances() throws Exception {
        Path graph = Path.of(Objects.requireNonNull(System.getenv("WUT_PLANNER_GRAPH")));
        Path first = temporary.resolve("first");
        Path crash = temporary.resolve("crash");
        Path restarting = temporary.resolve("restarting");
        Path releaseHandshake = temporary.resolve("release-handshake");
        Path sent = temporary.resolve("sent");
        Path program = temporary.resolve("planner");
        Files.writeString(program, "#!/bin/sh\nif [ ! -e '" + first + "' ]; then\n"
                + "touch '" + first + "'\ninitial=yes\nelse\ntouch '" + restarting + "'\n"
                + "while [ ! -e '" + releaseHandshake + "' ]; do sleep 0.005; done\nfi\n"
                + "printf '%s\\n' '{\"ready\":true,\"schema_version\":\"0.2\",\"graph_version\":\"campus-mm-0.5\"}'\n"
                + "while IFS= read -r line; do\necho sent >> '" + sent + "'\n"
                + "if [ \"$initial\" = yes ]; then\nwhile [ ! -e '" + crash + "' ]; do sleep 0.005; done\nexit 17\nfi\n"
                + "printf '%s\\n' '{\"schema_version\":\"0.2\",\"status\":\"NO_ROUTE\",\"error\":{\"code\":\"NO_EDGE\"}}'\ndone\n");
        assertTrue(program.toFile().setExecutable(true));
        var cleanupEntered = new CountDownLatch(1);
        var releaseCleanup = new CountDownLatch(1);
        var launches = new java.util.concurrent.atomic.AtomicInteger();
        var directory = new PlaceCatalog(graph);
        try (var planner = new PlannerCli<>(program, graph, PlannerSettings.defaults(), directory::available,
                new PlannerResultValidator(directory.snapshot().graphVersion()), System::nanoTime, persistent -> {
                    Process process = PlannerProcessGroup.startServe(program, graph);
                    return launches.incrementAndGet() == 1 ? new HeldCleanup(process, cleanupEntered, releaseCleanup) : process;
                })) {
            var app = new SpringApplication(CommuteBrainApplication.class);
            app.addInitializers(ctx -> {
                ctx.getEnvironment().getPropertySources().addFirst(new MapPropertySource("message-test", Map.of(
                        "server.port", "0", "spring.main.banner-mode", "off", "wut.planner.exe", program.toString(),
                        "wut.planner.graph", graph.toString(), "wut.planner.mode", "persistent")));
                ctx.addBeanFactoryPostProcessor(factory -> {
                    ((org.springframework.beans.factory.support.BeanDefinitionRegistry) factory).removeBeanDefinition("plannerTransport");
                    factory.registerSingleton("plannerTransport", planner);
                });
            });
            planner.start();
            try (var context = app.run()) {
                assertSame(planner, context.getBean(PlannerCli.class));
                await(planner::available);
                var active = HTTP.sendAsync(request(context, "/api/route-queries", LEGACY), HttpResponse.BodyHandlers.ofString());
                await(() -> Files.exists(sent));
                var oldWaiting = HTTP.sendAsync(request(context, "/api/route-queries", LEGACY), HttpResponse.BodyHandlers.ofString());
                PlannerBoundedHttpTest.awaitEvents(planner, "ADMITTED", 2);
                var newWaiting = HTTP.sendAsync(request(context, "/api/v1/route-queries", MANUAL), HttpResponse.BodyHandlers.ofString());
                PlannerBoundedHttpTest.awaitEvents(planner, "ADMITTED", 3);
                Files.createFile(crash);
                assertEquals(502, active.get(2, TimeUnit.SECONDS).statusCode(), "The original failed exchange keeps its protocol error");
                assertTrue(cleanupEntered.await(2, TimeUnit.SECONDS));
                assertEquals(PlannerCli.State.CLEANING, planner.status().state());
                assertBoth(context, "规划服务故障恢复中，请稍后重试");
                assertUnavailable(oldWaiting.get(2, TimeUnit.SECONDS), "规划服务故障恢复中，请稍后重试");
                assertUnavailable(newWaiting.get(2, TimeUnit.SECONDS), "规划服务故障恢复中，请稍后重试");
                releaseCleanup.countDown();
                await(() -> planner.status().state() == PlannerCli.State.RECOVERING);
                assertBoth(context, "规划服务故障恢复中，请稍后重试");
                await(() -> Files.exists(restarting));
                assertEquals(PlannerCli.State.STARTING, planner.status().state());
                assertBoth(context, "规划服务故障恢复中，请稍后重试");
                assertEquals(1, Files.readAllLines(sent).size(), "No rejected or waiting query may be replayed");
                Files.createFile(releaseHandshake);
                await(planner::available);
                assertEquals(200, HTTP.send(request(context, "/api/v1/route-queries", MANUAL), HttpResponse.BodyHandlers.ofString()).statusCode());
                assertEquals(2, Files.readAllLines(sent).size(), "Only explicit retry reaches the recovered planner");
                planner.close();
                assertBoth(context, "规划服务或数据不可用");
            } finally {
                releaseCleanup.countDown();
                Files.writeString(crash, "go");
                Files.writeString(releaseHandshake, "go");
            }
        }
    }

    private static final class HeldCleanup extends Process {
        private final Process delegate;
        private final CountDownLatch entered;
        private final CountDownLatch release;
        HeldCleanup(Process delegate, CountDownLatch entered, CountDownLatch release) {
            this.delegate = delegate; this.entered = entered; this.release = release;
        }
        public OutputStream getOutputStream() { return delegate.getOutputStream(); }
        public InputStream getInputStream() { return delegate.getInputStream(); }
        public InputStream getErrorStream() { return delegate.getErrorStream(); }
        public int waitFor() throws InterruptedException { return delegate.waitFor(); }
        public boolean waitFor(long timeout, TimeUnit unit) throws InterruptedException { return delegate.waitFor(timeout, unit); }
        public int exitValue() { return delegate.exitValue(); }
        public boolean isAlive() { return delegate.isAlive(); }
        public long pid() { return delegate.pid(); }
        public ProcessHandle toHandle() { return delegate.toHandle(); }
        public Stream<ProcessHandle> descendants() {
            entered.countDown();
            try { assertTrue(release.await(5, TimeUnit.SECONDS), "Cleanup gate timed out"); }
            catch (InterruptedException interrupted) { Thread.currentThread().interrupt(); throw new IllegalStateException(interrupted); }
            return delegate.descendants();
        }
        public void destroy() { delegate.destroy(); }
        public Process destroyForcibly() { delegate.destroyForcibly(); return this; }
    }
}
