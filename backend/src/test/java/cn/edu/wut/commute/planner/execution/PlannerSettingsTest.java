package cn.edu.wut.commute.planner.execution;

import java.time.Duration;
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

class PlannerSettingsTest {
    private PlannerSettings settings(Duration initial, Duration stable) {
        return new PlannerSettings("", "", "persistent", Duration.ofSeconds(10), Duration.ofSeconds(6),
                65536, 1048576, 10, initial, stable);
    }

    @Test void recoverySafetyLimitsApplyWithoutSpringAndBeforeNanosecondConversion() {
        for (Duration invalid : new Duration[] {null, Duration.ZERO, Duration.ofSeconds(-1),
                Duration.ofSeconds(1).minusNanos(1), Duration.ofSeconds(30).plusNanos(1), Duration.ofSeconds(Long.MAX_VALUE)})
            assertThrows(IllegalArgumentException.class, () -> settings(invalid, Duration.ofSeconds(60)));
        for (Duration invalid : new Duration[] {null, Duration.ZERO, Duration.ofSeconds(-1),
                Duration.ofSeconds(60).minusNanos(1), Duration.ofSeconds(600).plusNanos(1), Duration.ofSeconds(Long.MAX_VALUE)})
            assertThrows(IllegalArgumentException.class, () -> settings(Duration.ofSeconds(1), invalid));
        assertEquals(Duration.ofSeconds(1), settings(Duration.ofSeconds(1), Duration.ofSeconds(60)).recoveryInitialBackoff());
        assertEquals(Duration.ofSeconds(600), settings(Duration.ofSeconds(30), Duration.ofSeconds(600)).recoveryStableWindow());
    }

    @Test void oldSettingsConstructorPreservesAllDefaults() {
        assertEquals(PlannerSettings.defaults(), new PlannerSettings("", "", "persistent", Duration.ofSeconds(10),
                Duration.ofSeconds(6), 65536, 1048576, 10));
    }
}
