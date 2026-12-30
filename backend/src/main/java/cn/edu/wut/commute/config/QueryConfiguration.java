package cn.edu.wut.commute.config;

import java.io.IOException;
import java.nio.file.Path;
import java.time.Clock;
import java.time.ZoneOffset;
import cn.edu.wut.commute.catalog.PlaceCatalog;
import cn.edu.wut.commute.planner.*;
import cn.edu.wut.commute.planner.execution.PlannerCli;
import cn.edu.wut.commute.query.*;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;

/** Spring lifecycle and property binding stay at the composition edge. */
@Configuration(proxyBeanMethods = false)
@EnableConfigurationProperties(PlannerProperties.class)
public class QueryConfiguration {
    @Bean
    PlaceDirectory placeDirectory(PlannerProperties properties) {
        String graph = properties.graph();
        if (!graph.isBlank()) {
            try { return new PlaceCatalog(Path.of(graph).toAbsolutePath()); }
            catch (IOException | tools.jackson.core.JacksonException | java.nio.file.InvalidPathException ignored) { /* Unavailable snapshot. */ }
        }
        return new PlaceDirectory() {
            public boolean available() { return false; }
            public boolean contains(PlaceId id) { return false; }
            public Snapshot snapshot() { throw new QueryFailure(QueryFailure.Category.UNAVAILABLE); }
        };
    }

    @Bean(initMethod = "start", destroyMethod = "close")
    PlannerCli<PlanningResult> plannerTransport(PlannerProperties properties, PlaceDirectory directory) {
        return new PlannerCli<>(Path.of(properties.exe()), Path.of(properties.graph()), properties.settings(),
                directory::available, new PlannerResultValidator(directory.available() ? directory.snapshot().graphVersion() : "unavailable"));
    }

    @Bean
    RuntimeHealth runtimeHealth(PlaceDirectory directory, PlannerCli<PlanningResult> transport) {
        return () -> {
            String version = null;
            try {
                var snapshot = directory.snapshot();
                if (directory.available()) version = snapshot.graphVersion();
            }
            catch (QueryFailure unavailable) { /* A replaced snapshot is reported, never an HTTP error from health. */ }
            boolean dataReady = version != null;
            var status = transport.status();
            String state = !dataReady && status.state() == PlannerCli.State.READY ? "FAILED" : status.state().name();
            return new RuntimeHealth.Status(true, dataReady, dataReady && status.ready(),
                    version, status.mode(), state, status.handshakeMs());
        };
    }

    @Bean
    RouteQuery routeQuery(PlaceDirectory directory, PlannerTransport<PlanningResult> transport, ObjectProvider<Clock> clocks) {
        return new RouteQuery(directory, new PlannerAdapter(transport), clocks.getIfAvailable(() -> Clock.system(ZoneOffset.ofHours(8))));
    }

}
