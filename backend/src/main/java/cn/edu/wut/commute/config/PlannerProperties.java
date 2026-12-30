package cn.edu.wut.commute.config;

import cn.edu.wut.commute.planner.execution.PlannerSettings;
import java.time.Duration;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;

@ConfigurationProperties("wut.planner")
public record PlannerProperties(@DefaultValue("") String exe, @DefaultValue("") String graph,
                                @DefaultValue("persistent") String mode,
                                @DefaultValue("10s") Duration startupTimeout,
                                @DefaultValue("6s") Duration shutdownTimeout,
                                @DefaultValue("65536") int maxInputBytes,
                                @DefaultValue("1048576") int maxOutputBytes,
                                @DefaultValue("10") int capacity,
                                @DefaultValue("1s") Duration recoveryInitialBackoff,
                                @DefaultValue("60s") Duration recoveryStableWindow) {
    @org.springframework.boot.context.properties.bind.ConstructorBinding
    public PlannerProperties {
        new PlannerSettings(exe, graph, mode, startupTimeout, shutdownTimeout, maxInputBytes, maxOutputBytes, capacity,
                recoveryInitialBackoff, recoveryStableWindow);
    }

    public PlannerProperties(String exe, String graph, String mode, Duration startupTimeout, Duration shutdownTimeout,
                             int maxInputBytes, int maxOutputBytes, int capacity) {
        this(exe, graph, mode, startupTimeout, shutdownTimeout, maxInputBytes, maxOutputBytes, capacity,
                Duration.ofSeconds(1), Duration.ofSeconds(60));
    }

    public PlannerSettings settings() {
        return new PlannerSettings(exe, graph, mode, startupTimeout, shutdownTimeout, maxInputBytes, maxOutputBytes, capacity,
                recoveryInitialBackoff, recoveryStableWindow);
    }
}
