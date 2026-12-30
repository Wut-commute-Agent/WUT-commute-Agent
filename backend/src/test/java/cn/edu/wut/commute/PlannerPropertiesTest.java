package cn.edu.wut.commute;

import cn.edu.wut.commute.config.PlannerProperties;
import java.time.Duration;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.springframework.boot.context.properties.bind.Bindable;
import org.springframework.boot.context.properties.bind.Binder;
import org.springframework.boot.context.properties.source.MapConfigurationPropertySource;
import static org.junit.jupiter.api.Assertions.*;

class PlannerPropertiesTest {
    private PlannerProperties bind(Map<String, ?> values) {
        return new Binder(new MapConfigurationPropertySource(values)).bindOrCreate("wut.planner", Bindable.of(PlannerProperties.class));
    }

    @Test void defaultsAndIndependentTimeouts() {
        var settings = bind(Map.of()).settings();
        assertEquals("persistent", settings.mode());
        assertEquals(Duration.ofSeconds(10), settings.startupTimeout());
        assertEquals(Duration.ofSeconds(6), settings.shutdownTimeout());
        assertEquals(65536, settings.maxInputBytes());
        assertEquals(1048576, settings.maxOutputBytes());
        assertEquals(10, settings.capacity());
        assertEquals(Duration.ofSeconds(1), settings.recoveryInitialBackoff());
        assertEquals(Duration.ofSeconds(60), settings.recoveryStableWindow());
        assertEquals(Duration.ofSeconds(6), bind(Map.of("wut.planner.startup-timeout", "3s")).settings().shutdownTimeout());
    }

    @Test void bindsPropertiesAndEnvironment() {
        var configured = bind(Map.of("wut.planner.exe", "/bin/planner", "wut.planner.graph", "/data/map",
                "wut.planner.mode", " CLI ", "wut.planner.max-input-bytes", "1024",
                "wut.planner.max-output-bytes", "2048", "wut.planner.capacity", "3" )).settings();
        assertEquals("/bin/planner", configured.exe());
        assertEquals("/data/map", configured.graph());
        assertFalse(configured.persistent());
        assertEquals(1024, configured.maxInputBytes());
        assertEquals(2048, configured.maxOutputBytes());
        assertEquals(3, configured.capacity());
        var env = new org.springframework.core.env.SystemEnvironmentPropertySource("systemEnvironment", Map.of(
                "WUT_PLANNER_EXE", "/env/planner", "WUT_PLANNER_GRAPH", "/env/graph", "WUT_PLANNER_MODE", "cli",
                "WUT_PLANNER_STARTUPTIMEOUT", "2s", "WUT_PLANNER_MAXINPUTBYTES", "512"));
        var fromEnv = new Binder(org.springframework.boot.context.properties.source.ConfigurationPropertySources.from(env))
                .bindOrCreate("wut.planner", Bindable.of(PlannerProperties.class)).settings();
        assertEquals("/env/planner", fromEnv.exe());
        assertEquals("/env/graph", fromEnv.graph());
        assertEquals("cli", fromEnv.mode());
        assertEquals(Duration.ofSeconds(2), fromEnv.startupTimeout());
        assertEquals(512, fromEnv.maxInputBytes());
    }

    @Test void springBindsRecoveryDefaultsUnitsBoundsAndEnvironmentIntoExecutionSettings() {
        for (var source : java.util.List.of(
                new org.springframework.core.env.MapPropertySource("defaults", Map.of()),
                new org.springframework.core.env.MapPropertySource("upper-bounds", Map.of(
                        "wut.planner.recovery-initial-backoff", "30s", "wut.planner.recovery-stable-window", "10m")),
                new org.springframework.core.env.SystemEnvironmentPropertySource("systemEnvironment", Map.of(
                        "WUT_PLANNER_RECOVERYINITIALBACKOFF", "1500ms", "WUT_PLANNER_RECOVERYSTABLEWINDOW", "PT90S")))) {
            try (var context = new org.springframework.context.annotation.AnnotationConfigApplicationContext()) {
                context.getEnvironment().getPropertySources().addFirst(source);
                context.register(BindingConfiguration.class);
                context.refresh();
                var properties = context.getBean(PlannerProperties.class);
                var settings = properties.settings();
                switch (source.getName()) {
                    case "defaults" -> {
                        assertEquals(Duration.ofSeconds(1), settings.recoveryInitialBackoff());
                        assertEquals(Duration.ofSeconds(60), settings.recoveryStableWindow());
                    }
                    case "upper-bounds" -> {
                        assertEquals(Duration.ofSeconds(30), settings.recoveryInitialBackoff());
                        assertEquals(Duration.ofSeconds(600), settings.recoveryStableWindow());
                    }
                    default -> {
                        assertEquals(Duration.ofMillis(1500), settings.recoveryInitialBackoff());
                        assertEquals(Duration.ofSeconds(90), settings.recoveryStableWindow());
                    }
                }
                assertEquals(properties.recoveryInitialBackoff(), settings.recoveryInitialBackoff());
                assertEquals(properties.recoveryStableWindow(), settings.recoveryStableWindow());
            }
        }
    }

    @Test void oldPropertiesConstructorPreservesRecoveryDefaults() {
        var properties = new PlannerProperties("", "", "persistent", Duration.ofSeconds(10), Duration.ofSeconds(6),
                65536, 1048576, 10);
        assertEquals(cn.edu.wut.commute.planner.execution.PlannerSettings.defaults(), properties.settings());
    }

    @org.springframework.context.annotation.Configuration(proxyBeanMethods = false)
    @org.springframework.boot.context.properties.EnableConfigurationProperties(PlannerProperties.class)
    static class BindingConfiguration {}

    @org.junit.jupiter.params.ParameterizedTest
    @org.junit.jupiter.params.provider.CsvSource({
            "recovery-initial-backoff,999ms", "recovery-initial-backoff,30001ms",
            "recovery-initial-backoff,0s", "recovery-initial-backoff,-1s",
            "recovery-initial-backoff,nonsense", "recovery-stable-window,59999ms",
            "recovery-stable-window,600001ms", "recovery-stable-window,0s",
            "recovery-stable-window,-1s", "recovery-stable-window,nonsense",
            "recovery-initial-backoff,' '", "recovery-stable-window,' '"
    })
    void unsafeRecoveryConfigurationRejectsSpringStartup(String key, String value) {
        try (var context = new org.springframework.context.annotation.AnnotationConfigApplicationContext()) {
            context.getEnvironment().getPropertySources().addFirst(
                    new org.springframework.core.env.MapPropertySource("recovery-test", Map.of("wut.planner." + key, value)));
            context.register(BindingConfiguration.class);
            assertThrows(org.springframework.beans.BeansException.class, context::refresh,
                    "Invalid recovery settings must fail startup, not become runtime unavailability");
        }
    }

    @Test void rejectsInvalidValues() {
        for (var entry : java.util.List.of(
                Map.entry("mode", "other"), Map.entry("startup-timeout", " "),
                Map.entry("shutdown-timeout", "0s"), Map.entry("startup-timeout", "61s"),
                Map.entry("max-input-bytes", "0"), Map.entry("max-output-bytes", "1048577"),
                Map.entry("capacity", "11"), Map.entry("capacity", "0"),
                Map.entry("max-input-bytes", "65537"), Map.entry("max-output-bytes", "-1"),
                Map.entry("shutdown-timeout", "-1s"), Map.entry("mode", " "),
                Map.entry("startup-timeout", "nonsense"), Map.entry("exe", "bad" + (char) 0 + "path"),
                Map.entry("graph", "bad" + (char) 0 + "path"))) {
            assertThrows(RuntimeException.class, () -> bind(Map.of("wut.planner." + entry.getKey(), entry.getValue())), entry.toString());
        }
    }
}
